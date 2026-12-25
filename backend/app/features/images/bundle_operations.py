"""Execution handler for offline image bundle export."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import signal
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.features.images import bundle_service as image_service
from app.features.images.bundle_schemas import BUNDLE_NAME_RE, IMAGE_NAME_RE, clean_platform

logger = logging.getLogger(__name__)

PLATFORM_PROBE_TIMEOUT = 30.0

# Stage-based progress for offline bundle export:
#   0/4 pulling -> 1/4 pulled -> 2/4 inspected -> 3/4 tar packed -> 4/4 sidecar/bundle committed
EXPORT_PROGRESS_TOTAL = 4
EXPORT_PROGRESS_UNIT = "stages"
# Emit a heartbeat while a long image pull produces no skopeo output.
PULL_HEARTBEAT_SECONDS = 12.0


class PlatformProbeError(RuntimeError):
    """Raised when skopeo cannot inspect an image's platform manifest."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except (ProcessLookupError, OSError):
            pass


async def _reap_process(proc: asyncio.subprocess.Process, timeout: float = 3.0) -> None:
    """Best-effort wait for a killed probe process so it does not linger."""
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout)
    except Exception:
        pass


async def _stream_process(cmd: list[str], ctx, *, capture_stdout: bool = False) -> tuple[int, bytes, str]:
    """Run a subprocess, stream combined output into task logs, and survive cancel."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **({"start_new_session": True} if os.name != "nt" else {}),
    )
    assert proc.stdout is not None and proc.stderr is not None
    chunks: list[str] = []

    async def read_stderr():
        while True:
            raw = await proc.stderr.readline()
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").strip()
            if text:
                chunks.append(text)
                ctx.emit(f"[mirrorx] {text}")

    stderr_task = asyncio.create_task(read_stderr())
    stdout_bytes = bytearray()
    try:
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            if capture_stdout:
                stdout_bytes.extend(raw)
            else:
                text = raw.decode("utf-8", errors="replace").strip()
                if text:
                    chunks.append(text)
                    ctx.emit(f"[mirrorx] {text}")
        await stderr_task
        code = await proc.wait()
        return code, bytes(stdout_bytes), "\n".join(chunks[-20:])
    except asyncio.CancelledError:
        _kill_process_tree(proc)
        for task in (stderr_task,):
            try:
                await asyncio.wait_for(task, timeout=2)
            except Exception:
                pass
        raise


def _skopeo_prefix() -> list[str]:
    cmd = [settings.SKOPEO_PATH]
    if settings.SKOPEO_DEBUG:
        cmd.append("--debug")
    return cmd


_TLS_HINT = "该 registry 可能使用自签证书或不受当前系统信任的证书；可在离线导出选项中关闭 TLS 校验（tls_verify=false）后重试。"
_TLS_ERROR_MARKERS = (
    "x509:",
    "tls: failed to verify certificate",
    "failed to verify certificate",
    "certificate signed by unknown authority",
    "certificate is valid for",
    "certificate has expired",
    "tls handshake",
)


def _tls_error_hint(message: str) -> str:
    """Append an actionable hint when skopeo fails due to certificate trust."""
    lower = message.lower()
    if any(marker in lower for marker in _TLS_ERROR_MARKERS) and "关闭 TLS 校验" not in message:
        return f"{message} {_TLS_HINT}"
    return message


async def _run_skopeo_copy(ctx, source: str, oci_dir: Path, tls_verify: bool, platform: str | None = None) -> None:
    selected = clean_platform(platform)
    cmd = _skopeo_prefix() + ["copy"]
    if selected:
        os_name, arch, *rest = selected.split("/")
        cmd.extend([f"--override-os={os_name}", f"--override-arch={arch}"])
        if rest:
            cmd.append(f"--override-variant={rest[0]}")
    else:
        cmd.append("--all")
    authfile = settings.REGISTRY_AUTH_FILE
    if authfile and os.path.isfile(authfile):
        cmd.append(f"--authfile={authfile}")
    if not tls_verify:
        cmd.append("--src-tls-verify=false")
    cmd.extend([f"docker://{source}", f"oci:{oci_dir}"])
    code, _, tail = await _stream_process(cmd, ctx)
    if code != 0:
        raise RuntimeError(
            _tls_error_hint(f"skopeo copy failed (exit {code}): {tail[:600] or 'unknown error'}")
        )


async def _run_skopeo_inspect(ctx, oci_dir: Path) -> bytes:
    cmd = _skopeo_prefix() + ["inspect", "--raw", f"oci:{oci_dir}"]
    code, raw, tail = await _stream_process(cmd, ctx, capture_stdout=True)
    if code != 0 or not raw:
        raise RuntimeError(f"skopeo inspect --raw failed (exit {code}): {tail[:600] or 'empty output'}")
    return raw


async def _pull_heartbeat(ctx, started_at: float) -> None:
    """Periodically log elapsed time so a quiet pull never looks stuck."""
    while True:
        await asyncio.sleep(max(0.001, PULL_HEARTBEAT_SECONDS))
        try:
            elapsed = max(0, int(round(time.monotonic() - started_at)))
            ctx.emit(f"[mirrorx] 仍在拉取镜像… 已耗时 {elapsed}s")
        except Exception:  # never let a log write abort the pull
            logger.debug("Failed to emit bundle export heartbeat", exc_info=True)


async def inspect_image_platforms(reference: str, tls_verify: bool = True) -> list[str]:
    """Return supported platforms for an image manifest list via skopeo inspect.

    This runs without a task/OperationContext so the API can probe before an
    export task exists. Failures are raised as PlatformProbeError (or ValueError
    for an invalid reference) and mapped to HTTP errors by the controller.
    """
    reference = str(reference or "").strip()
    if not reference or not IMAGE_NAME_RE.match(reference) or ".." in reference:
        raise ValueError("镜像引用格式不合法，例如 docker.io/library/nginx:latest")
    cmd = _skopeo_prefix() + ["inspect", "--raw"]
    authfile = settings.REGISTRY_AUTH_FILE
    if authfile and os.path.isfile(authfile):
        cmd.append(f"--authfile={authfile}")
    if not tls_verify:
        cmd.append("--tls-verify=false")
    cmd.append(f"docker://{reference}")
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **({"start_new_session": True} if os.name != "nt" else {}),
        )
    except FileNotFoundError as exc:
        raise PlatformProbeError(f"未找到 skopeo 可执行文件：{settings.SKOPEO_PATH}") from exc
    except OSError as exc:
        raise PlatformProbeError(f"无法启动 skopeo 探测架构：{exc}") from exc
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=PLATFORM_PROBE_TIMEOUT)
    except asyncio.TimeoutError as exc:
        _kill_process_tree(proc)
        await _reap_process(proc)
        raise PlatformProbeError(f"探测镜像架构超时（{PLATFORM_PROBE_TIMEOUT:g} 秒），请检查镜像源或网络后重试。") from exc
    except asyncio.CancelledError:
        _kill_process_tree(proc)
        await _reap_process(proc)
        raise
    code = proc.returncode if proc.returncode is not None else 1
    if code != 0:
        detail = (stderr or b"").decode("utf-8", errors="replace").strip()
        if not detail:
            detail = (stdout or b"").decode("utf-8", errors="replace").strip()
        detail = " | ".join(detail.splitlines()[-3:])[:600] or "未知错误"
        raise PlatformProbeError(_tls_error_hint(f"探测镜像架构失败（退出码 {code}）：{detail}"))
    try:
        data = json.loads((stdout or b"").decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise PlatformProbeError("镜像源返回的架构清单不是有效的 JSON。") from exc
    if not isinstance(data, dict) or not isinstance(data.get("manifests"), list):
        return []
    found: list[str] = []
    for item in data["manifests"]:
        if not isinstance(item, dict):
            continue
        platform = item.get("platform")
        if not isinstance(platform, dict):
            continue
        os_name = str(platform.get("os") or "").strip().lower()
        arch = str(platform.get("architecture") or "").strip().lower()
        variant = str(platform.get("variant") or "").strip().lower()
        if not os_name or not arch or os_name == "unknown" or arch == "unknown":
            continue
        name = f"{os_name}/{arch}" + (f"/{variant}" if variant and variant != "unknown" else "")
        try:
            name = clean_platform(name)
        except ValueError:
            continue
        if name and name not in found:
            found.append(name)
    priority = {"linux/amd64": 0, "linux/arm64": 1, "linux/arm/v7": 2, "linux/arm/v6": 3}

    def _sort_key(name: str) -> tuple[int, str]:
        base = "/".join(name.split("/")[:2])
        return (priority.get(base, 10), name)

    found.sort(key=_sort_key)
    return found


def manifest_info(raw: bytes) -> tuple[str, list[str]]:
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        data = {}
    platforms: list[str] = []
    if isinstance(data, dict) and isinstance(data.get("manifests"), list):
        for item in data["manifests"]:
            platform = item.get("platform") if isinstance(item, dict) else None
            if not isinstance(platform, dict):
                continue
            os_name = platform.get("os") or ""
            arch = platform.get("architecture") or ""
            variant = platform.get("variant") or ""
            if os_name and arch and os_name != "unknown":
                name = f"{os_name}/{arch}" + (f"/{variant}" if variant else "")
                if name not in platforms:
                    platforms.append(name)
    if not platforms:
        platforms = ["single-arch"]
    return digest, platforms


def _directory_stats(path: Path) -> tuple[int, int]:
    total = 0
    blobs = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
            if "blobs" in item.parts:
                blobs += 1
    return total, blobs


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _make_tar(oci_dir: Path, export_path: Path) -> None:
    export_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = export_path.with_suffix(export_path.suffix + ".tmp")
    try:
        with tarfile.open(tmp, "w") as archive:
            for child in sorted(oci_dir.iterdir()):
                archive.add(child, arcname=f"oci/{child.name}", recursive=True)
        os.replace(tmp, export_path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _cleanup_partial_bundle(root: Path, bundle_name: str) -> None:
    """Best-effort cleanup of an unfinished export; never touches valid bundles."""
    if not BUNDLE_NAME_RE.match(bundle_name) or ".." in bundle_name:
        return
    try:
        images_root = (root / "images").resolve()
        exports_root = (root / "exports").resolve()
        bundle_root = (images_root / bundle_name)
        if bundle_root.exists():
            resolved = bundle_root.resolve()
            if resolved != images_root and resolved.parent == images_root:
                shutil.rmtree(resolved, ignore_errors=True)
        if exports_root.is_dir():
            for name in (f"{bundle_name}.tar", f"{bundle_name}.json"):
                candidate = (exports_root / name).resolve()
                if candidate.parent == exports_root and candidate.is_file():
                    candidate.unlink(missing_ok=True)
    except OSError:
        logger.debug("Failed to clean partial bundle %s", bundle_name, exc_info=True)


async def run_image_bundle_export(task, ctx) -> dict:
    """Pull an image into a local OCI layout and export a tar + sidecar.json."""
    spec = task.spec or {}
    source = str(spec.get("source_image") or task.source_image or "")
    bundle_name = str(spec.get("bundle_name") or Path(task.target_image).stem)
    # Defense in depth: the API validates these values when creating the task,
    # but a persisted/edited spec must never be able to escape the store root.
    if not source or not IMAGE_NAME_RE.match(source) or ".." in source:
        return {"success": False, "error": "离线镜像包源镜像引用不合法。"}
    if not BUNDLE_NAME_RE.match(bundle_name) or ".." in bundle_name:
        return {"success": False, "error": "离线镜像包名称不合法。"}
    try:
        platform = clean_platform(spec.get("platform"))
    except ValueError as exc:
        return {"success": False, "error": f"离线镜像包架构参数不合法：{exc}"}
    tls_verify = bool(spec.get("tls_verify", True))
    db = ctx.session()
    try:
        try:
            root = image_service.store_root()
        except image_service.ImageError as exc:
            return {"success": False, "error": exc.detail}
        images_root = root / "images"
        exports_root = root / "exports"
        images_root.mkdir(parents=True, exist_ok=True)
        exports_root.mkdir(parents=True, exist_ok=True)
        bundle_root = images_root / bundle_name
        oci_dir = bundle_root / "oci"
        export_path = exports_root / f"{bundle_name}.tar"
        sidecar_path = exports_root / f"{bundle_name}.json"
        try:
            if bundle_root.exists():
                shutil.rmtree(bundle_root)
            bundle_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {"success": False, "error": f"清理旧镜像包目录失败：{exc}"}

        try:
            ctx.update_task(
                phase="pulling",
                progress_current=0,
                progress_total=EXPORT_PROGRESS_TOTAL,
                progress_unit=EXPORT_PROGRESS_UNIT,
                speed_bps=0,
                eta_seconds=None,
            )
            ctx.emit(f"[mirrorx] 拉取镜像到本地 OCI 镜像仓：{source}")
            ctx.emit(
                f"[mirrorx] 开始拉取镜像（平台：{platform or '全部平台'}），"
                f"长拉取期间每 {PULL_HEARTBEAT_SECONDS:g} 秒报告一次耗时"
            )
            pull_started = time.monotonic()
            if platform:
                copy_coro = _run_skopeo_copy(ctx, source, oci_dir, tls_verify, platform=platform)
            else:
                # Keep the four-argument call for compatibility with existing
                # handlers/tests that monkeypatch the old signature.
                copy_coro = _run_skopeo_copy(ctx, source, oci_dir, tls_verify)
            # Awaiting the copy as a task means a cancellation of this handler
            # propagates into _stream_process (kills skopeo and reaps it) before
            # we cancel and await the heartbeat below.
            copy_task = asyncio.ensure_future(copy_coro)
            heartbeat = asyncio.create_task(_pull_heartbeat(ctx, pull_started))
            try:
                await copy_task
            finally:
                heartbeat.cancel()
                try:
                    await heartbeat
                except (asyncio.CancelledError, Exception):
                    pass
            ctx.update_task(progress_current=1)
            ctx.emit(
                f"[mirrorx] 镜像拉取完成（已耗时 {time.monotonic() - pull_started:.1f}s），"
                f"本地 OCI 布局：{oci_dir}"
            )
            ctx.update_task(phase="inspecting", progress_current=1)
            ctx.emit("[mirrorx] 开始检查镜像清单：读取 digest 与可用平台")
            raw = await _run_skopeo_inspect(ctx, oci_dir)
            digest, detected_platforms = manifest_info(raw)
            platforms = [platform] if platform else detected_platforms
            size_bytes, blobs = _directory_stats(oci_dir)
            ctx.update_task(progress_current=2)
            ctx.emit(
                f"[mirrorx] 镜像清单检查完成：digest={digest}，"
                f"平台={', '.join(platforms) or '未知'}，"
                f"OCI 内容 {size_bytes} 字节 / {blobs} 个 blob"
            )
            ctx.update_task(phase="packaging", progress_current=2)
            ctx.emit(f"[mirrorx] 开始打包离线镜像 tar：{export_path}")
            _make_tar(oci_dir, export_path)
            ctx.update_task(progress_current=3)
            tar_size = export_path.stat().st_size
            ctx.emit(f"[mirrorx] 离线镜像 tar 打包完成：{export_path}（{tar_size} 字节），开始计算 sha256")
            tar_sha = _sha256_file(export_path)
            ctx.update_task(phase="finalizing", progress_current=3)
            ctx.emit(f"[mirrorx] tar sha256 计算完成：{tar_sha}，写入 sidecar 与隐藏索引")
            sidecar = {
                "schema": "mirrorx-image-bundle/v1",
                "bundle_name": bundle_name,
                "source_ref": source,
                "manifest_digest": digest,
                "platforms": platforms,
                "size_bytes": size_bytes,
                "blobs": blobs,
                "tar_sha256": tar_sha,
                "created_at": _iso_now(),
                "product": "MirrorX",
            }
            sidecar_path.write_text(json.dumps(sidecar, ensure_ascii=False, indent=2), encoding="utf-8")
            ctx.emit(f"[mirrorx] sidecar 已写入：{sidecar_path}")
            try:
                image_service.register_exported_bundle(
                    db,
                    root,
                    bundle_name=bundle_name,
                    source_ref=source,
                    manifest_digest=digest,
                    platforms=platforms,
                    size_bytes=size_bytes,
                    blobs=blobs,
                    tar_sha256=tar_sha,
                    task_id=task.id,
                    created_at=sidecar["created_at"],
                    finished_at=sidecar["created_at"],
                )
            except Exception as exc:
                raise RuntimeError(f"写入离线镜像包隐藏索引失败：{exc}") from exc
            ctx.update_task(progress_current=4)
            ctx.emit(f"[mirrorx] 离线镜像包导出完成：{export_path}（{size_bytes} 字节，{len(platforms)} 个平台）")
            return {
                "success": True,
                "result": {
                    "bundle_name": bundle_name,
                    "manifest_digest": digest,
                    "platforms": platforms,
                    "size_bytes": size_bytes,
                    "export_path": str(export_path),
                    "tar_sha256": tar_sha,
                },
            }
        except asyncio.CancelledError:
            _cleanup_partial_bundle(root, bundle_name)
            ctx.emit("[mirrorx] 离线镜像包导出已取消")
            raise
        except Exception as exc:
            message = _tls_error_hint(str(exc)[:1200])
            _cleanup_partial_bundle(root, bundle_name)
            ctx.emit(f"[mirrorx] 离线镜像包导出失败：{message}")
            return {"success": False, "error": message}
    finally:
        db.close()
