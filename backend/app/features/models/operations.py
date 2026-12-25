"""Execution handlers for model download and integrity verification tasks.

This module only implements the domain work; task state, logs, cancellation
persistence, webhooks and queue slot accounting stay in app.execution.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.features.models import integrity, service as model_service, tokens
from app.features.models.log_paths import worker_log_path
from app.features.models.schemas import DIR_RE, RESERVED_DIRS, clean_repo_id, clean_revision
from app.features.models.settings_adapter import model_settings
from app.features.models.worker import PREFIX

logger = logging.getLogger(__name__)
_integrity = integrity.IntegrityService(model_settings)
BACKEND_DIR = Path(__file__).resolve().parents[3]
MODEL_PROGRESS_LOG_INTERVAL_SECONDS = 10.0


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _model_root() -> str:
    root = (settings.MODEL_ROOT or "").strip()
    if not root or not os.path.isdir(root):
        raise model_service.ModelError("模型库未配置或挂载不可用。", 503)
    return os.path.abspath(root)


def _kill_process_tree(proc: asyncio.subprocess.Process, force: bool = True) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL if force else signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except (ProcessLookupError, OSError):
            pass


def _marker_payload(task_id: int) -> dict:
    return {"managed_by": "MirrorX", "task_id": task_id, "updated_at": _iso_now()}


def _write_marker(target: Path, task_id: int) -> None:
    target.mkdir(parents=True, exist_ok=True)
    marker = target / ".mirrorx.json"
    tmp = target / f".mirrorx.json.{task_id}.tmp"
    tmp.write_text(json.dumps(_marker_payload(task_id), ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, marker)


def _endpoints_for(provider: str, token: str | None) -> tuple[str, list[str]]:
    if provider == "huggingface":
        primary = (settings.MODEL_HF_ENDPOINT or os.getenv("HF_ENDPOINT") or "https://huggingface.co").strip().rstrip("/")
        endpoints = [primary]
        if not token:
            for fallback in model_settings.hf_fallback_endpoints:
                if fallback and fallback not in endpoints:
                    endpoints.append(fallback)
        return primary, endpoints
    endpoint = (settings.MODEL_MODELSCOPE_ENDPOINT or "https://www.modelscope.cn").strip().rstrip("/")
    return endpoint, [endpoint]


def _redact(text: str, token: str | None) -> str:
    if token:
        return text.replace(token, "***")
    return text


def _read_tail(path: Path, limit: int = 600, token: str | None = None) -> str:
    try:
        data = path.read_text(encoding="utf-8", errors="replace").replace("\r", "\n")
    except OSError:
        return ""
    lines = [line.strip() for line in data.splitlines() if line.strip()]
    return _redact(" | ".join(lines[-3:])[-limit:], token)


def _write_private_config(path: Path, config: dict) -> None:
    """Write the worker config atomically with owner-only permissions.

    The file may briefly contain the provider token; never create it with the
    process umask first (that would expose it before a later chmod).
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False)
    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


async def run_model_pull(task, ctx) -> dict:
    """Download a model using the isolated model worker subprocess."""
    spec = task.spec or {}
    provider = str(spec.get("provider") or "huggingface").strip()
    if provider not in {"huggingface", "modelscope"}:
        return {"success": False, "error": "不支持的模型下载来源。"}
    try:
        repo_id = clean_repo_id(str(spec.get("repo_id") or task.source_image or ""))
        revision = clean_revision(spec.get("revision")) or ("main" if provider == "huggingface" else "master")
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    dir_name = str(spec.get("dir_name") or Path(task.target_image).name)
    allow = spec.get("allow_patterns") or []
    ignore = spec.get("ignore_patterns") or []
    token = tokens.get(task.id)
    if not repo_id or not dir_name:
        return {"success": False, "error": "模型下载任务缺少仓库或目录参数。"}
    # Validate again at the execution boundary: the API validates the same
    # rule, but task specs can be edited or produced by an older row.
    if not DIR_RE.match(dir_name) or dir_name.startswith(".") or dir_name.lower() in RESERVED_DIRS:
        return {"success": False, "error": "模型目录名不合法，只允许根目录下的一级目录。"}
    try:
        root = _model_root()
    except model_service.ModelError as exc:
        return {"success": False, "error": exc.detail}
    target = Path(root, dir_name)
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        return {"success": False, "error": "目标路径不是受管目录。"}
    if target.is_dir() and not (target / ".mirrorx.json").is_file():
        return {"success": False, "error": "目标目录已存在且不是模型库受管下载目录，拒绝覆盖。"}
    _write_marker(target, task.id)
    primary, endpoints = _endpoints_for(provider, token)
    state_dir = Path(settings.STATE_DIR).resolve()
    config_dir = state_dir / "task_configs"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / f"{task.id}.json"
    config = {
        "provider": provider,
        "repo_id": repo_id,
        "revision": revision,
        "local_dir": str(target),
        "allow_patterns": allow,
        "ignore_patterns": ignore,
        "endpoint": primary,
        "endpoints": endpoints,
        "token": token,
        "progress_interval": 0.6,
        "max_workers": 4,
        "disable_xet": bool(settings.MODEL_HF_DISABLE_XET),
    }
    log_path = worker_log_path(task.id)
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"success": False, "error": f"无法创建模型下载日志目录：{exc}"}
    try:
        _write_private_config(config_path, config)
    except OSError as exc:
        return {"success": False, "error": f"无法写入模型下载任务配置：{exc}"}
    env = os.environ.copy()
    env.update({
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HUB_DISABLE_PROGRESS_BARS": "1",
        "HF_HUB_DISABLE_XET": "1" if settings.MODEL_HF_DISABLE_XET else "0",
        "TQDM_DISABLE": "1",
    })
    cmd = [sys.executable, "-m", "app.features.models.worker", "--config", str(config_path)]
    kwargs: dict = {}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    proc: asyncio.subprocess.Process | None = None
    done_event: dict | None = None
    error_event: dict | None = None
    last_percent = -1
    last_progress_log_at = time.monotonic()
    download_started_at = time.monotonic()
    log_handle = None
    try:
        ctx.update_task(phase="metadata")
        ctx.emit(f"[mirrorx] 开始下载模型 {repo_id}@{revision} → {target}")
        log_handle = open(log_path, "a", encoding="utf-8", errors="replace")
        log_handle.write(f"\n=== MirrorX model task {task.id} · {provider} · {repo_id} · {revision} ===\n")
        log_handle.flush()
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=log_handle,
            **kwargs,
        )
        assert proc.stdout is not None
        async for raw in proc.stdout:
            text = raw.decode("utf-8", errors="replace").strip()
            if not text.startswith(PREFIX):
                continue
            try:
                event = json.loads(text[len(PREFIX):])
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            etype = event.get("type")
            if etype == "stage":
                stage = str(event.get("stage") or "running")
                ctx.update_task(phase=stage)
                ctx.emit(f"[mirrorx] 阶段：{stage}")
            elif etype == "meta":
                total = int(event.get("bytes_total") or 0)
                files = int(event.get("files_total") or 0)
                download_started_at = time.monotonic()
                last_progress_log_at = download_started_at
                ctx.emit(f"[mirrorx] 上游元数据：{files} 个文件，{total} 字节")
                if files or total:
                    ctx.emit(f"[mirrorx] 开始下载 {files} 个文件，共 {total} 字节")
                ctx.update_task(progress_total=total, progress_unit="bytes" if total else "files", phase="downloading")
            elif etype == "progress":
                current = max(0, int(event.get("bytes_downloaded") or 0))
                total = max(0, int(event.get("bytes_total") or 0))
                ctx.update_task(
                    phase="downloading",
                    progress_current=current,
                    progress_total=total,
                    progress_unit="bytes",
                    speed_bps=max(0.0, float(event.get("speed_bps") or 0)),
                    eta_seconds=int(event["eta_seconds"]) if isinstance(event.get("eta_seconds"), (int, float)) and event["eta_seconds"] >= 0 else None,
                )
                percent = int(current * 100 / total) if total else -1
                now = time.monotonic()
                percent_milestone = (
                    percent >= 0
                    and percent != last_percent
                    and (percent - last_percent >= 10 or percent == 100)
                )
                timed_heartbeat = now - last_progress_log_at >= MODEL_PROGRESS_LOG_INTERVAL_SECONDS
                if percent_milestone or timed_heartbeat:
                    if percent >= 0:
                        last_percent = percent
                        ctx.emit(f"[mirrorx] 下载进度 {percent}% · {current}/{total} 字节")
                    else:
                        ctx.emit(f"[mirrorx] 下载进度（总量未知）· {current} 字节")
                    last_progress_log_at = now
            elif etype == "file_done":
                relative = str(event.get("path") or "").strip()
                if relative:
                    size = max(0, int(event.get("bytes") or 0))
                    elapsed = max(0.0, time.monotonic() - download_started_at)
                    ctx.emit(
                        f"[mirrorx] 文件完成：{_redact(relative, token)}（{size} 字节，耗时 {elapsed:.1f}s）"
                    )
            elif etype == "warning":
                warning = _redact(str(event.get("message") or "").strip(), token)
                if warning:
                    ctx.emit(f"[mirrorx] 警告：{warning[:500]}")
            elif etype == "done":
                done_event = event
                actual = max(0, int(event.get("bytes_downloaded") or 0))
                total = max(actual, int(event.get("bytes_total") or 0))
                ctx.update_task(progress_current=actual, progress_total=total, progress_unit="bytes", speed_bps=0, eta_seconds=None)
                ctx.emit(f"[mirrorx] 下载完成：{actual} 字节，{int(event.get('files_total') or 0)} 个文件")
            elif etype == "error":
                error_event = event
                ctx.emit(f"[mirrorx] 下载错误：{_redact(str(event.get('message') or '下载失败'), token)[:500]}")
        return_code = await proc.wait()
        if return_code != 0 or done_event is None or error_event is not None:
            message = str((error_event or {}).get("message") or "").strip()
            if not message:
                message = f"模型下载进程异常退出（退出码 {return_code}）。"
            message = _redact(message, token)
            tail = _read_tail(log_path, token=token)
            if tail:
                message = f"{message} {tail}"[-1200:]
            return {"success": False, "error": message}

        # Manifest write is best effort: a completed download stays completed
        # if upstream metadata is temporarily unreachable.
        manifest_written = False
        ctx.update_task(phase="manifest")
        try:
            manifest = await asyncio.to_thread(
                _integrity.bind_model,
                str(target),
                provider=provider,
                repo_id=repo_id,
                revision=revision,
                token=None,
                allow_patterns=allow,
                ignore_patterns=ignore,
                source="download",
            )
            manifest_written = True
            ctx.emit(f"[mirrorx] 上游隐藏清单已写入：{integrity.MANIFEST_NAME}（{manifest.get('file_count', 0)} 个文件）")
        except Exception as exc:
            ctx.emit(f"[mirrorx] 上游隐藏清单写入失败（不影响下载完成，可稍后手动绑定）：{exc}")
        try:
            db = ctx.session()
            try:
                model_service.refresh_one(db, dir_name)
            finally:
                db.close()
            ctx.emit("[mirrorx] 模型库索引已更新")
        except Exception as exc:
            logger.warning("Model index refresh failed for task %d: %s", task.id, exc)
        ctx.update_task(phase="completed")
        return {
            "success": True,
            "result": {
                "dir_name": dir_name,
                "target": str(target),
                "provider": provider,
                "repo_id": repo_id,
                "revision": revision,
                "manifest_written": manifest_written,
            },
        }
    except asyncio.CancelledError:
        if proc is not None and proc.returncode is None:
            _kill_process_tree(proc, force=True)
            try:
                await asyncio.wait_for(proc.wait(), timeout=3)
            except Exception:
                pass
        ctx.emit("[mirrorx] 模型下载任务已取消")
        raise
    finally:
        if proc is not None and proc.returncode is None:
            _kill_process_tree(proc, force=True)
        if log_handle is not None:
            try:
                log_handle.close()
            except OSError:
                pass
        try:
            config_path.unlink(missing_ok=True)
        except OSError:
            pass


async def run_model_verify(task, ctx) -> dict:
    """Verify a model directory against live upstream metadata."""
    spec = task.spec or {}
    model_id = str(spec.get("model_id") or "")
    db = ctx.session()
    try:
        row = model_service.find_row(db, model_id)
        if row is None:
            return {"success": False, "error": "模型资产不存在，可能已被移除。"}
        path = row.path
        dir_name = row.dir_name
        manifest = integrity.read_manifest(path) if os.path.isdir(path) else None
        if manifest is None:
            return {"success": False, "error": "该模型尚未绑定上游，请先绑定并写入隐藏校验清单。"}
    finally:
        db.close()
    token = tokens.get(task.id)
    file_count = len(manifest.get("files") or [])
    ctx.update_task(phase="verify", progress_current=0, progress_total=file_count, progress_unit="files")
    ctx.emit(f"[mirrorx] 开始校验模型 {model_id} · {manifest.get('repo_id')}@{manifest.get('revision')}")
    try:
        report = await asyncio.to_thread(_integrity.verify_model, path, manifest, token=token)
    except integrity.IntegrityError as exc:
        return {"success": False, "error": exc.detail}
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("Model verification failed for task %d", task.id)
        return {"success": False, "error": f"完整性校验失败：{type(exc).__name__}: {exc}"}
    counts = report.get("counts") or {}
    ctx.emit(
        f"[mirrorx] 校验完成：状态={report.get('status')}，已通过 {counts.get('verified', 0)}/{counts.get('expected_files', 0)}，"
        f"缺失 {counts.get('missing', 0)}，多出 {counts.get('extra', 0)}，哈希不一致 {counts.get('modified', 0)}，"
        f"大小不一致 {counts.get('size_mismatch', 0)}，无法读取 {counts.get('unreadable', 0)}"
    )
    if report.get("commit_changed"):
        ctx.emit(f"[mirrorx] 上游 commit 已变化：{report.get('manifest_commit')} → {report.get('upstream_commit')}")
    for issue in (report.get("issues") or [])[:12]:
        ctx.emit(f"[mirrorx] 差异 {issue.get('type')}: {issue.get('path')}")
    db = ctx.session()
    try:
        row = model_service.find_row(db, model_id)
        if row is not None:
            fresh = integrity.read_manifest(path)
            if fresh:
                model_service._apply_manifest(row, fresh)
            db.commit()
    finally:
        db.close()
    ctx.update_task(phase="completed", progress_current=file_count, progress_total=file_count, progress_unit="files")
    return {
        "success": True,
        "result": {
            "model_id": model_id,
            "status": report.get("status"),
            "counts": counts,
            "checked_at": report.get("checked_at"),
            "commit_changed": bool(report.get("commit_changed")),
            "manifest_commit": report.get("manifest_commit"),
            "upstream_commit": report.get("upstream_commit"),
        },
    }
