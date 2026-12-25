"""Isolated download worker.

The backend launches this module as a child process so a slow or blocking
provider SDK call can never stall the API event loop. Machine-readable events
are written to stdout with a unique prefix; all SDK output is redirected to
stderr, which the backend captures in the task log.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import stat
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, TextIO


PREFIX = "@@MD@@"


def _emit(stream: TextIO, event: dict[str, Any]) -> None:
    try:
        stream.write(PREFIX + json.dumps(event, ensure_ascii=False) + "\n")
        stream.flush()
    except (OSError, ValueError):
        pass


def _redact(text: str, token: str | None) -> str:
    if token:
        return text.replace(token, "***")
    return text


def _print_redacted_exc(token: str | None) -> None:
    """Write a traceback to stderr without ever echoing the access token."""
    try:
        text = traceback.format_exc()
        if token:
            text = text.replace(token, "***")
        print(text, file=sys.stderr, end="" if text.endswith("\n") else "\n")
    except Exception:
        pass


def _tree_bytes(local_dir: str, *, include_hidden: bool = True) -> int:
    total = 0
    for root, dirs, files in os.walk(local_dir, followlinks=False):
        if not include_hidden:
            dirs[:] = [d for d in dirs if not d.startswith(".")]
        for filename in files:
            if not include_hidden and filename.startswith("."):
                continue
            full = os.path.join(root, filename)
            try:
                info = os.stat(full, follow_symlinks=True)
                if stat.S_ISREG(info.st_mode):
                    total += int(info.st_size)
            except OSError:
                continue
    return total


_INTERNAL_DIRS = {".cache", ".msc", ".mv", "._____temp", "__pycache__"}
_MARKER_FILE = ".mirrorx.json"
_INTEGRITY_MANIFEST_FILE = ".mirrorx-integrity.json"
_TEMP_ARTIFACT_SUFFIXES = (".incomplete", ".part", ".tmp")


def _final_tree_bytes(local_dir: str) -> int:
    """Bytes of real model files, excluding SDK caches and our ownership marker."""
    total = 0
    for root, dirs, files in os.walk(local_dir, followlinks=False):
        dirs[:] = [d for d in dirs if d not in _INTERNAL_DIRS]
        for filename in files:
            if root == local_dir and (
                filename == _MARKER_FILE
                or filename == _INTEGRITY_MANIFEST_FILE
                or filename.startswith(f"{_INTEGRITY_MANIFEST_FILE}.")
            ):
                continue
            full = os.path.join(root, filename)
            try:
                info = os.stat(full, follow_symlinks=True)
                if stat.S_ISREG(info.st_mode):
                    total += int(info.st_size)
            except OSError:
                continue
    return total


def _is_temp_artifact(filename: str) -> bool:
    """True for in-progress SDK/tool temp files (never counted as delivered files)."""
    return filename.lower().endswith(_TEMP_ARTIFACT_SUFFIXES)


def _leftover_temp_files(local_dir: str) -> list[str]:
    """Visible temp files left in the delivered tree (excludes internal SDK caches)."""
    found: list[str] = []
    for root, dirs, names in os.walk(local_dir, followlinks=False):
        dirs[:] = [d for d in dirs if d not in _INTERNAL_DIRS]
        for filename in names:
            if root == local_dir and (
                filename == _MARKER_FILE
                or filename == _INTEGRITY_MANIFEST_FILE
                or filename.startswith(f"{_INTEGRITY_MANIFEST_FILE}.")
            ):
                continue
            if not _is_temp_artifact(filename):
                continue
            full = os.path.join(root, filename)
            try:
                if not os.path.isfile(full):
                    continue
            except OSError:
                continue
            found.append(os.path.relpath(full, local_dir).replace(os.sep, "/"))
    return sorted(found)


def _model_files(local_dir: str) -> dict[str, int]:
    """Return completed model files (relative path -> bytes), excluding SDK caches/markers/temp files."""
    files: dict[str, int] = {}
    for root, dirs, names in os.walk(local_dir, followlinks=False):
        dirs[:] = [d for d in dirs if d not in _INTERNAL_DIRS]
        for filename in names:
            if root == local_dir and (
                filename == _MARKER_FILE
                or filename == _INTEGRITY_MANIFEST_FILE
                or filename.startswith(f"{_INTEGRITY_MANIFEST_FILE}.")
            ):
                continue
            if _is_temp_artifact(filename):
                continue
            full = os.path.join(root, filename)
            try:
                info = os.stat(full, follow_symlinks=True)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            relative = os.path.relpath(full, local_dir).replace(os.sep, "/")
            files[relative] = int(info.st_size)
    return files


class ProgressMonitor(threading.Thread):
    def __init__(
        self,
        local_dir: str,
        total_bytes: int,
        interval: float,
        emit: Callable[[dict[str, Any]], None],
    ):
        super().__init__(daemon=True, name="mirrorx-model-progress")
        self.local_dir = local_dir
        self.total_bytes = max(0, int(total_bytes))
        self.interval = max(0.25, float(interval))
        self.emit = emit
        self._stop_event = threading.Event()
        self._last_bytes = 0
        self._last_time = time.monotonic()
        self._speed = 0.0
        self._lock = threading.Lock()
        # Files already present before this run (resume/partial dir) are not
        # reported as newly completed; newly appearing final files are.
        self._seen_files: set[str] = set(_model_files(local_dir).keys())

    def sample(self) -> int:
        current = _tree_bytes(self.local_dir, include_hidden=True)
        now = time.monotonic()
        elapsed = max(now - self._last_time, 1e-6)
        delta = max(0, current - self._last_bytes)
        instant = delta / elapsed
        self._speed = instant if self._speed <= 0 else 0.65 * self._speed + 0.35 * instant
        self._last_bytes = current
        self._last_time = now
        total = self.total_bytes
        shown = min(current, total) if total > 0 else current
        eta = None
        if total > 0 and self._speed > 32:
            eta = int(max(0, total - shown) / self._speed)
        with self._lock:
            self.emit(
                {
                    "type": "progress",
                    "bytes_downloaded": int(shown),
                    "bytes_total": total,
                    "speed_bps": int(self._speed),
                    "eta_seconds": eta,
                    "stage": "downloading",
                }
            )
            for relative, size in _model_files(self.local_dir).items():
                if relative in self._seen_files:
                    continue
                self._seen_files.add(relative)
                self.emit({"type": "file_done", "path": relative, "bytes": int(size)})
        return current

    def run(self) -> None:
        while not self._stop_event.wait(self.interval):
            self.sample()

    def finish(self) -> int:
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout=3)
        # One final scan guarantees newly completed files get a file_done event
        # even when a fast download finishes before the next timer tick.
        try:
            self.sample()
        except Exception:
            pass
        leftovers = _leftover_temp_files(self.local_dir)
        if leftovers:
            with self._lock:
                self.emit(
                    {
                        "type": "warning",
                        "message": (
                            f"下载目录中发现 {len(leftovers)} 个未完成的临时文件残留（如 {leftovers[0]}），"
                            "未计入已完成文件；可能是上次下载中断留下的，请检查后清理。"
                        ),
                    }
                )
        return _final_tree_bytes(self.local_dir)


def _normalize_patterns(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _filter_modelscope_files(files: list[dict[str, Any]], allow: list[str], ignore: list[str]) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for item in files:
        if item.get("Type") == "tree":
            continue
        path = str(item.get("Path") or item.get("Name") or "")
        if not path:
            continue
        if ignore and any(fnmatch.fnmatch(path, pattern) for pattern in ignore):
            continue
        if allow and not any(fnmatch.fnmatch(path, pattern) for pattern in allow):
            continue
        selected.append(item)
    return selected


def _hf_metadata(config: dict[str, Any]) -> tuple[int, int]:
    from huggingface_hub import snapshot_download

    allow = _normalize_patterns(config.get("allow_patterns"))
    ignore = _normalize_patterns(config.get("ignore_patterns"))
    files = snapshot_download(
        config["repo_id"],
        repo_type="model",
        revision=config.get("revision") or None,
        dry_run=True,
        token=config.get("token") or None,
        endpoint=config.get("endpoint") or None,
        allow_patterns=allow or None,
        ignore_patterns=ignore or None,
    )
    total = sum(int(getattr(f, "file_size", 0) or 0) for f in files)
    return total, len(files)


def _hf_download(config: dict[str, Any]) -> str:
    from huggingface_hub import snapshot_download

    allow = _normalize_patterns(config.get("allow_patterns"))
    ignore = _normalize_patterns(config.get("ignore_patterns"))
    return snapshot_download(
        config["repo_id"],
        repo_type="model",
        revision=config.get("revision") or None,
        local_dir=config["local_dir"],
        token=config.get("token") or None,
        endpoint=config.get("endpoint") or None,
        allow_patterns=allow or None,
        ignore_patterns=ignore or None,
        max_workers=int(config.get("max_workers") or 4),
    )


def _ms_metadata(config: dict[str, Any]) -> tuple[int, int]:
    from modelscope.hub.api import HubApi

    api = HubApi(token=config.get("token") or None, endpoint=config.get("endpoint") or None)
    files = api.get_model_files(
        config["repo_id"],
        revision=config.get("revision") or "master",
        recursive=True,
        endpoint=config.get("endpoint") or None,
    )
    selected = _filter_modelscope_files(
        list(files),
        _normalize_patterns(config.get("allow_patterns")),
        _normalize_patterns(config.get("ignore_patterns")),
    )
    total = sum(int(item.get("Size") or 0) for item in selected)
    return total, len(selected)


def _ms_download(config: dict[str, Any]) -> str:
    from modelscope import snapshot_download

    allow = _normalize_patterns(config.get("allow_patterns"))
    ignore = _normalize_patterns(config.get("ignore_patterns"))
    return snapshot_download(
        config["repo_id"],
        revision=config.get("revision") or "master",
        local_dir=config["local_dir"],
        allow_patterns=allow or None,
        ignore_patterns=ignore or None,
        max_workers=int(config.get("max_workers") or 4),
        token=config.get("token") or None,
        endpoint=config.get("endpoint") or None,
    )


def _error_status_codes(exc: BaseException, raw: str) -> set[int]:
    """Extract HTTP status codes from SDK exceptions and their cause chain."""
    codes: set[int] = set()
    current: BaseException | None = exc
    seen: set[int] = set()
    for _ in range(6):
        if current is None or id(current) in seen:
            break
        seen.add(id(current))
        for candidate in (getattr(current, "status_code", None), getattr(getattr(current, "response", None), "status_code", None)):
            try:
                code = int(candidate)
            except (TypeError, ValueError):
                continue
            if 100 <= code <= 599:
                codes.add(code)
        current = current.__cause__ or current.__context__
    for match in re.finditer(r"(?<![0-9A-Za-z])([45][0-9]{2})(?![0-9A-Za-z])", raw):
        codes.add(int(match.group(1)))
    return codes


def _friendly_error(exc: BaseException, provider: str, token: str | None) -> str:
    label = "Hugging Face" if provider == "huggingface" else "ModelScope"
    # High-level SDK errors (for example Hugging Face's DryRunError) often hide
    # the useful HTTP status in their __cause__. Walk the chain so a 429 or 404
    # is reported accurately instead of being mistaken for an auth failure
    # because the wrapper happens to mention the word "authentication".
    pieces: list[str] = []
    current: BaseException | None = exc
    seen: set[int] = set()
    for _ in range(6):
        if current is None or id(current) in seen:
            break
        seen.add(id(current))
        piece = str(current).strip()
        if piece and piece not in pieces:
            pieces.append(piece)
        current = current.__cause__ or current.__context__
    raw = "\n".join(pieces)
    if token:
        raw = raw.replace(token, "***")
    lower = raw.lower()
    name = type(exc).__name__
    detail = raw[:360] or name
    codes = _error_status_codes(exc, raw)
    xet = "xet" in lower or "hf_xet" in lower
    not_found = 404 in codes or any(
        part in lower
        for part in ("404", "not found", "does not exist", "not exist", "repository not found")
    )
    rate_limited = 429 in codes or any(part in lower for part in ("too many requests", "rate limit"))
    gated = any(
        part in lower
        for part in (
            "gated repo",
            "gated model",
            "this repository is gated",
            "awaiting a review",
            "requires you to be authenticated",
            "you must be authenticated",
            "access to model is restricted",
            "repository is restricted",
        )
    )
    if xet:
        return (
            f"{label} 下载失败：当前下载路径启用了 Xet 存储，但镜像端点或运行环境不支持 Xet。"
            "请设置 MODEL_HF_DISABLE_XET=true（默认已开启）并重启服务后重试。"
        )
    # 404/not-found is the most specific signal and must win over generic
    # phrases such as "cannot be accessed" that may appear in the same message.
    if not_found:
        explicit_auth = bool(codes & {401, 403}) or any(
            part in lower for part in ("unauthorized", "forbidden", "authentication failed")
        )
        if explicit_auth:
            return "仓库或指定版本不存在，或当前 Token 无权访问该仓库。请核对仓库 ID 和版本号；受限仓库请提供有权限的 Token。"
        return "仓库或指定版本不存在。请确认仓库 ID、版本号以及提供商是否正确。"
    if rate_limited:
        return f"{label} 当前触发请求频率限制（429）。请稍后重试，或在部署环境中配置可用的镜像端点。"
    if gated:
        return "该仓库为受限仓库，需要在提供商处申请访问权限，并在「高级设置」中填写有权限的 Token。"
    if 401 in codes or any(part in lower for part in ("401", "unauthorized", "authentication failed", "authentication error", "invalid token", "bad credentials")):
        return "身份验证失败（401）。请检查 Token 是否有效，并确认仓库 ID 是否正确；受限或需授权的仓库需要提供有权限的 Token。"
    if 403 in codes or any(part in lower for part in ("403", "forbidden")):
        return "没有访问权限（403）。请确认当前 Token 拥有读取该仓库的权限。"
    if any(part in lower for part in ("no space left", "disk full", "enospc")):
        return "目标存储空间不足，下载已停止。清理空间后可点击重试继续。"
    if isinstance(exc, PermissionError) or "winerror 5" in lower or "[errno 13]" in lower:
        return "写入目标目录失败：服务账号没有写权限。请检查 NFS 导出权限或目录属主。"
    if any(part in lower for part in ("timed out", "timeout", "readtimeout", "connecttimeout")):
        return f"连接 {label} 超时。请检查服务器网络、代理或镜像端点配置后重试。"
    if any(part in lower for part in ("connection", "ssl", "eof", "name or service not known", "temporary failure", "max retries")):
        return f"无法连接 {label}。请检查服务器网络、DNS、代理或镜像端点配置后重试。"
    if "dry run" in lower or "cannot be accessed" in lower:
        return f"无法访问 {label} 仓库。请检查服务器网络、代理、镜像端点配置以及 Token。"
    return f"{label} 下载失败：{detail}"


def run_worker(config: dict[str, Any], emit: Callable[[dict[str, Any]], None]) -> int:
    provider = config.get("provider")
    local_dir = str(config.get("local_dir") or "")
    token = config.get("token") or None
    if provider not in {"huggingface", "modelscope"}:
        emit({"type": "error", "message": "不支持的下载来源。"})
        return 2
    if not local_dir or not os.path.isabs(local_dir):
        emit({"type": "error", "message": "目标目录无效。"})
        return 2
    if provider == "huggingface":
        # Must be set before huggingface_hub is imported: its constants module
        # reads HF_HUB_DISABLE_XET at import time. Mirrors generally lack Xet.
        os.environ["HF_HUB_DISABLE_XET"] = "0" if config.get("disable_xet") is False else "1"

    emit({"type": "stage", "stage": "metadata"})
    total_bytes = 0
    files_total = 0
    try:
        if provider == "huggingface":
            configured = config.get("endpoints") or [config.get("endpoint")]
            endpoints: list[str | None] = []
            for value in configured:
                cleaned = str(value).strip().rstrip("/") if value else None
                if cleaned not in endpoints:
                    endpoints.append(cleaned)
            if not endpoints:
                endpoints = [None]
            failures: list[tuple[str | None, BaseException]] = []
            selected: str | None = None
            last_error: BaseException | None = None
            for endpoint in endpoints:
                config["endpoint"] = endpoint
                try:
                    total_bytes, files_total = _hf_metadata(config)
                    selected = endpoint
                    last_error = None
                    break
                except Exception as exc:
                    failures.append((endpoint, exc))
                    last_error = exc
                    print(
                f"[mirrorx] metadata failed on endpoint={endpoint or 'default'}: "
                        f"{type(exc).__name__}: {_redact(str(exc), token)[:400]}",
                        file=sys.stderr,
                        flush=True,
                    )
            if last_error is not None:
                # Prefer an actionable rate-limit/auth/not-found error over a
                # generic connection failure from another endpoint.
                chosen = last_error
                for marker in ("429", "rate limit", "too many requests", "401", "403", "404", "gated", "not found", "does not exist"):
                    hit = next((exc for _, exc in failures if marker in str(exc).lower()), None)
                    if hit is not None:
                        chosen = hit
                        break
                raise chosen
            config["endpoint"] = selected
            print(
            f"[mirrorx] huggingface endpoint selected: {selected or 'default'}",
                file=sys.stderr,
                flush=True,
            )
        else:
            total_bytes, files_total = _ms_metadata(config)
    except Exception as exc:
        # Never continue blindly: some SDK versions return an existing
        # local_dir instead of raising when the repo is unreachable, which
        # would otherwise turn a failed download into a false success.
        message = _friendly_error(exc, provider, token)
        print(
                f"[mirrorx] metadata lookup failed: {type(exc).__name__}: {_redact(str(exc), token)}",
            file=sys.stderr,
            flush=True,
        )
        _print_redacted_exc(token)
        emit({"type": "error", "message": message})
        return 2
    emit(
        {
            "type": "meta",
            "bytes_total": int(total_bytes),
            "files_total": int(files_total),
            "stage": "downloading",
        }
    )
    print(
                f"[mirrorx] provider={provider} repo={config.get('repo_id')} revision={config.get('revision')} "
        f"endpoint={config.get('endpoint') or 'official/default'} target={local_dir} expected_bytes={total_bytes}",
        file=sys.stderr,
        flush=True,
    )

    monitor = ProgressMonitor(
        local_dir,
        total_bytes,
        float(config.get("progress_interval") or 0.6),
        emit,
    )
    monitor.start()
    try:
        if provider == "huggingface":
            result = _hf_download(config)
        else:
            result = _ms_download(config)
    except Exception as exc:
        actual = monitor.finish()
        message = _friendly_error(exc, provider, token)
        print(
                f"[mirrorx] download failed after {actual} bytes: {type(exc).__name__}: {_redact(str(exc), token)}",
            file=sys.stderr,
            flush=True,
        )
        _print_redacted_exc(token)
        emit({"type": "error", "message": message, "bytes_downloaded": int(actual)})
        return 2

    actual = monitor.finish()
    emit({"type": "stage", "stage": "finalizing"})
    if total_bytes > 0 and actual < int(total_bytes):
        message = (
            f"下载未完整完成：目标目录仅写入 {actual} 字节，仓库清单为 {total_bytes} 字节。"
            "这通常表示网络中断或镜像端点提前结束，请查看日志后重试继续。"
        )
        print(f"[mirrorx] incomplete download: {actual} < {total_bytes}", file=sys.stderr, flush=True)
        emit({"type": "error", "message": message, "bytes_downloaded": int(actual)})
        return 2
    final_total = max(int(total_bytes), int(actual))
    emit(
        {
            "type": "done",
            "bytes_downloaded": int(actual),
            "bytes_total": final_total,
            "files_total": int(files_total),
            "result": str(result) if result is not None else local_dir,
        }
    )
    print(f"[mirrorx] download complete: {actual} bytes in {local_dir}", file=sys.stderr, flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    protocol_stream = sys.stdout
    sys.stdout = sys.stderr
    parser = argparse.ArgumentParser(description="MirrorX model download worker")
    parser.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    path = Path(args.config)
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _emit(protocol_stream, {"type": "error", "message": f"无法读取下载配置：{exc}"})
        return 2
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    try:
        return run_worker(config, lambda event: _emit(protocol_stream, event))
    except Exception as exc:  # last-resort guard so the parent always receives an error
        token = config.get("token") if isinstance(config, dict) else None
        _print_redacted_exc(token)
        provider = config.get("provider") if isinstance(config, dict) else "huggingface"
        _emit(protocol_stream, {"type": "error", "message": _friendly_error(exc, provider, token)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
