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
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.features.images import bundle_service as image_service
from app.features.images.bundle_schemas import BUNDLE_NAME_RE, IMAGE_NAME_RE
from app.features.models.orm import ImageBundle

logger = logging.getLogger(__name__)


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


async def _run_skopeo_copy(ctx, source: str, oci_dir: Path, tls_verify: bool) -> None:
    cmd = _skopeo_prefix() + ["copy", "--all"]
    authfile = settings.REGISTRY_AUTH_FILE
    if authfile and os.path.isfile(authfile):
        cmd.append(f"--authfile={authfile}")
    if not tls_verify:
        cmd.append("--src-tls-verify=false")
    cmd.extend([f"docker://{source}", f"oci:{oci_dir}"])
    code, _, tail = await _stream_process(cmd, ctx)
    if code != 0:
        raise RuntimeError(f"skopeo copy failed (exit {code}): {tail[:600] or 'unknown error'}")


async def _run_skopeo_inspect(ctx, oci_dir: Path) -> bytes:
    cmd = _skopeo_prefix() + ["inspect", "--raw", f"oci:{oci_dir}"]
    code, raw, tail = await _stream_process(cmd, ctx, capture_stdout=True)
    if code != 0 or not raw:
        raise RuntimeError(f"skopeo inspect --raw failed (exit {code}): {tail[:600] or 'empty output'}")
    return raw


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


def _update_bundle(db, bundle_name: str, **fields) -> None:
    bundle = db.query(ImageBundle).filter(ImageBundle.bundle_name == bundle_name).first()
    if bundle is None:
        bundle = ImageBundle(bundle_name=bundle_name, source_ref=fields.get("source_ref") or "", state="exporting")
        db.add(bundle)
    for key, value in fields.items():
        if hasattr(bundle, key):
            setattr(bundle, key, value)
    db.commit()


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
    tls_verify = bool(spec.get("tls_verify", True))
    db = ctx.session()
    bundle_row = None
    try:
        bundle_row = db.query(ImageBundle).filter(ImageBundle.bundle_name == bundle_name).first()
        if bundle_row is not None:
            bundle_row.state = "exporting"
            bundle_row.error = None
            bundle_row.finished_at = None
            bundle_row.task_id = task.id
            db.commit()
        try:
            root = image_service.store_root()
        except image_service.ImageError as exc:
            if bundle_row is not None:
                bundle_row.state = "failed"
                bundle_row.error = exc.detail
                db.commit()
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
            if bundle_row is not None:
                bundle_row.state = "failed"
                bundle_row.error = f"清理旧镜像包目录失败：{exc}"
                db.commit()
            return {"success": False, "error": f"清理旧镜像包目录失败：{exc}"}

        try:
            ctx.update_task(phase="pulling")
            ctx.emit(f"[mirrorx] 拉取镜像到本地 OCI 镜像仓：{source}")
            await _run_skopeo_copy(ctx, source, oci_dir, tls_verify)
            ctx.update_task(phase="inspecting")
            raw = await _run_skopeo_inspect(ctx, oci_dir)
            digest, platforms = manifest_info(raw)
            size_bytes, blobs = _directory_stats(oci_dir)
            ctx.update_task(phase="packaging")
            _make_tar(oci_dir, export_path)
            tar_sha = _sha256_file(export_path)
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
            _update_bundle(
                db,
                bundle_name,
                source_ref=source,
                manifest_digest=digest,
                platforms_json=json.dumps(platforms, ensure_ascii=False),
                size_bytes=size_bytes,
                state="exported",
                oci_path=str(oci_dir),
                export_path=str(export_path),
                sidecar_path=str(sidecar_path),
                tar_sha256=tar_sha,
                blobs=blobs,
                task_id=task.id,
                error=None,
                finished_at=_now(),
            )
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
            try:
                _update_bundle(db, bundle_name, state="failed", error="cancelled", finished_at=_now())
            except Exception:
                db.rollback()
            ctx.emit("[mirrorx] 离线镜像包导出已取消")
            raise
        except Exception as exc:
            message = str(exc)[:1200]
            try:
                _update_bundle(db, bundle_name, state="failed", error=message, finished_at=_now())
            except Exception:
                db.rollback()
            ctx.emit(f"[mirrorx] 离线镜像包导出失败：{message}")
            return {"success": False, "error": message}
    finally:
        db.close()
