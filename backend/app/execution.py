"""Shared sync execution logic.

Single source of truth for running a sync task and persisting results.
Used by both the scheduler and the queue runner.

Concurrency control: Maximum 3 simultaneous sync operations.
Additional tasks wait in DB (last_status='queued') and are picked up
by the queue runner when slots become available.
"""

import asyncio
import concurrent.futures
import json
import logging
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone

from app.config import settings
from app.database import SessionLocal
from app.models import SyncLog, SyncTask
from app.sync_engine import inspect_image_metadata, sync_image

logger = logging.getLogger(__name__)

# ── Concurrency Control ────────────────────────────────────────

# Maximum concurrent sync operations
MAX_CONCURRENT_SYNCS = 3

# Semaphore to limit concurrent executions (must be used in the same event loop)
_sync_semaphore = asyncio.Semaphore(MAX_CONCURRENT_SYNCS)

# Track currently running tasks: {task_id: started_at}
_running_tasks: dict[int, datetime] = {}
_running_tasks_lock = threading.Lock()


def get_running_count() -> int:
    """Return the number of currently running sync tasks."""
    with _running_tasks_lock:
        return len(_running_tasks)


def get_queued_count() -> int:
    """Return the number of queued tasks waiting for execution slot."""
    db = SessionLocal()
    try:
        count = db.query(SyncTask).filter(SyncTask.last_status == "queued").count()
        return count
    finally:
        db.close()


def get_running_tasks() -> list[int]:
    """Return list of currently running task IDs."""
    with _running_tasks_lock:
        return list(_running_tasks.keys())


def can_start_sync() -> bool:
    """Check if we can start a new sync (under concurrency limit)."""
    return get_running_count() < MAX_CONCURRENT_SYNCS


# ── Active Execution Registry & Cancel Support ─────────────────

# Map task_id -> asyncio.Task for ongoing execute_sync calls.
_active_executions: dict[int, asyncio.Task] = {}
# Task ids that received an explicit user cancellation request.
_cancel_requests: set[int] = set()
# Task ids whose next repo-sync run should ignore the target diff.
_force_full_requests: set[int] = set()
_state_lock = threading.Lock()


def _is_cancel_requested(task_id: int) -> bool:
    with _state_lock:
        return task_id in _cancel_requests


def get_active_task(task_id: int) -> asyncio.Task | None:
    """Return the running asyncio.Task for a task_id, or None if not running."""
    with _state_lock:
        return _active_executions.get(task_id)


def request_force_full(task_id: int) -> None:
    """Mark the next repo-sync run to ignore the target diff (full re-sync)."""
    with _state_lock:
        _force_full_requests.add(task_id)


def is_force_full_requested(task_id: int) -> bool:
    with _state_lock:
        return task_id in _force_full_requests


def register_execution(task_id: int) -> None:
    """Register the current asyncio task so it can be cancelled via the API.

    Used by execute_sync and by the repo-sync producer, so that
    cancel_sync()/cancel_and_wait() work for both kinds of work.
    """
    try:
        current = asyncio.current_task()
    except RuntimeError:
        current = None
    with _state_lock:
        existing = _active_executions.get(task_id)
        # A duplicate dispatch must never steal cancellation ownership from the
        # execution that is already running. Keep the original task registered.
        if existing is not None and existing is not current and not existing.done():
            logger.warning("Task %d already has an active execution; keeping existing registration", task_id)
            return
        _active_executions[task_id] = current


def unregister_execution(task_id: int) -> None:
    """Remove the execution from the registry and clear any cancel/force-full request."""
    try:
        current = asyncio.current_task()
    except RuntimeError:
        current = None
    with _state_lock:
        existing = _active_executions.get(task_id)
        # A duplicate caller returning early must not unregister (or clear the
        # cancel flags of) the real running execution.
        if existing is not None and current is not None and existing is not current:
            return
        _active_executions.pop(task_id, None)
        _cancel_requests.discard(task_id)
        _force_full_requests.discard(task_id)


def request_cancel(task_id: int) -> None:
    """Record a user cancellation request (thread-safe, any thread)."""
    with _state_lock:
        _cancel_requests.add(task_id)


async def _await_task_ended(task: asyncio.Task) -> None:
    """Await a cancelled task without swallowing the outcome for the caller."""
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        pass


async def cancel_sync(task_id: int, timeout: float = 10.0) -> bool:
    """Cancel an ongoing execution from within the event loop and wait for it.

    Returns True when the execution stopped (or was not running),
    False when it did not stop within the timeout.
    """
    request_cancel(task_id)
    task = get_active_task(task_id)
    if task is None:
        return True
    task.cancel()
    try:
        await asyncio.wait_for(_await_task_ended(task), timeout)
    except asyncio.TimeoutError:
        logger.error("Task %d did not stop within %.1fs after cancel", task_id, timeout)
        return False
    return True


def cancel_and_wait(task_id: int, timeout: float = 10.0) -> bool:
    """Thread-safe cancel usable from sync API handlers (threadpool threads).

    Cancels the ongoing execute_sync task and blocks until it finishes.
    Returns True when the execution stopped, False on timeout.
    """
    request_cancel(task_id)
    task = get_active_task(task_id)
    if task is None:
        return True
    task.cancel()
    loop = task.get_loop()
    if loop.is_running():
        future = asyncio.run_coroutine_threadsafe(_await_task_ended(task), loop)
        try:
            future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            logger.error("Task %d did not stop within %.1fs after cancel", task_id, timeout)
            return False
    return True


# ── Stream Buffers for Real-time Logs ─────────────────────────────

# In-memory log buffers for real-time streaming: {task_id: deque[str]}
_stream_buffers: dict[int, deque] = {}
_stream_lock = threading.Lock()


def get_stream_buffer(task_id: int) -> deque | None:
    """Return the log buffer for a task (returns None if not running)."""
    with _stream_lock:
        return _stream_buffers.get(task_id)


def create_stream_buffer(task_id: int) -> deque:
    """Create a new stream buffer for a task (called when sync starts)."""
    with _stream_lock:
        if task_id not in _stream_buffers:
            _stream_buffers[task_id] = deque(maxlen=5000)
        return _stream_buffers[task_id]


def clear_stream_buffer(task_id: int) -> None:
    """Clear the log buffer after a sync completes."""
    with _stream_lock:
        _stream_buffers.pop(task_id, None)


# ── Sync Progress (best-effort, layer-count based) ────────────────

# In-memory progress for running tasks: {task_id: {...}}. Populated from a
# best-effort `skopeo inspect` probe plus "Copying blob" output lines. A
# missing entry (probe failed, repo-parent dispatch) means "no progress UI".
_sync_progress: dict[int, dict] = {}

# skopeo's non-TTY copy output announces every layer it starts:
#   "Copying blob sha256:<digest>"
# Keep the algorithm prefix in the captured digest: blob_sizes (from
# skopeo inspect) is keyed by the full "sha256:..." string. Retries and
# multi-arch copies re-print the same lines, so progress must be counted
# per distinct digest, not per line.
_COPYING_BLOB_RE = re.compile(r"Copying blob ((?:sha\d+):[0-9a-fA-F]{2,128})")


def get_sync_progress(task_id: int) -> dict | None:
    """Snapshot of best-effort progress for a running sync.

    Progress is an ESTIMATE: skopeo's non-TTY output only reveals which
    layers have started copying. When per-layer sizes are known (inspect
    probe succeeded), percent is byte-weighted and a sliding-window
    download-rate estimate (bytes of newly started layers / elapsed time)
    is included; both must be presented as approximate by the UI.
    """
    with _state_lock:
        progress = _sync_progress.get(task_id)
        if not progress:
            return None
        total = progress["layers_total"]
        if total <= 0:
            return None

        now = time.monotonic()
        done = len(progress["started"])
        cum_now = progress["cum_bytes"]

        # Advance the sliding window even without new blob starts, and trim
        # samples older than a minute.
        history: list[tuple[float, int]] = progress["history"]
        history.append((now, cum_now))
        while len(history) > 2 and now - history[0][0] > 60:
            history.pop(0)

        # Byte-weighted percent when layer sizes are known AND at least one
        # started layer matched a known blob — smoother than the per-layer
        # count. Fall back to the layer ratio whenever byte accounting is
        # unavailable (no blob_sizes, inspect returned no sizes, or the
        # output digests could not be joined with the metadata), so the UI
        # never shows 0% while layers are visibly progressing.
        total_bytes = progress["size_bytes"]
        if progress.get("blob_sizes") and total_bytes > 0 and cum_now > 0:
            percent = min(99, round(cum_now / total_bytes * 100))
        else:
            percent = min(99, round(done / total * 100))

        # Rate estimate from the newest sample that is at least ~6s old.
        rate = None
        for ts, cum in reversed(history):
            dt = now - ts
            if dt >= 6:
                if cum_now > cum:
                    rate = int((cum_now - cum) / dt)
                break

        return {
            "percent": percent,
            "layers_total": total,
            "layers_done": done,
            "size_bytes": total_bytes,
            "architectures": list(progress["architectures"]),
            "rate_bytes_per_sec": rate,
        }


async def execute_sync(task_id: int, on_output=None, force: bool = False, pre_started: bool = False) -> None:
    """Execute a single sync operation with concurrency control.

    Registers the execution in the active registry so it can be cancelled
    via the API (cancel_sync / cancel_and_wait), then delegates to
    _execute_locked which holds the concurrency semaphore.

    Args:
        task_id: ID of the SyncTask to execute
        on_output: Optional callable(line: str) -> None for real-time output
        force: If True, execute regardless of task status (for manual runs)
        pre_started: If True, queue_runner already set last_status='running'
                     in DB — skip the status update to avoid overwriting.
    """
    # ── Concurrency Control ──────────────────────────────────────
    logger.info(
        "Task %d requesting sync slot (running: %d)",
        task_id, get_running_count()
    )

    # Register the asyncio task so it can be cancelled via the API.
    register_execution(task_id)
    try:
        try:
            await _execute_locked(task_id, on_output, force, pre_started)
        except asyncio.CancelledError:
            # Cancelled either while waiting for a slot or inside _execute_locked.
            # Distinguish a user cancel from a service shutdown and persist the
            # final state so the task does not stay stuck as 'running'.
            cancelled = _is_cancel_requested(task_id)
            status = "cancelled" if cancelled else "failed"
            error = "Task cancelled by user" if cancelled else "Task cancelled (service shutdown)"
            logger.warning("Task %d cancelled (requested=%s)", task_id, cancelled)
            _persist_task_state(task_id, status, error)
            raise
    finally:
        unregister_execution(task_id)


async def _execute_locked(task_id: int, on_output=None, force: bool = False, pre_started: bool = False) -> None:
    """Run the sync body while holding the concurrency semaphore.

    Split out from execute_sync() so the semaphore-holding section can be
    wrapped with the execution registry (cancellation support) and a
    cancellation handler that persists the task's final state.
    """
    async with _sync_semaphore:
        # ── Check for double execution ────────────────────────────
        with _running_tasks_lock:
            if task_id in _running_tasks:
                logger.warning("Task %d is already running, skipping duplicate dispatch", task_id)
                # If pre_started, revert DB status from 'running' back to 'failed'
                # to prevent the task from being stuck forever
                if pre_started and get_active_task(task_id) is asyncio.current_task():
                    _revert_pre_started(task_id)
                return  # return inside semaphore — slot is released correctly
            started_at = datetime.now(timezone.utc)
            _running_tasks[task_id] = started_at

        logger.info(
            "Task %d acquired sync slot (now running: %d)",
            task_id, get_running_count()
        )

        # ── Execute Sync ────────────────────────────────────────
        db = SessionLocal()
        try:
            task = db.get(SyncTask, task_id)
            if not task:
                logger.error("Task %d not found, cannot sync", task_id)
                # If pre_started, the queue runner already set last_status='running'
                # but the task was deleted — no DB row exists, nothing to revert
                return

            # Skip if not active (unless force=True for manual execution)
            if not force and task.status != "active":
                logger.info("Task %d is %s, skipping scheduled sync", task_id, task.status)
                # If we pre_started this task but it's now paused/completed,
                # revert DB status so it doesn't stay stuck as 'running'
                if pre_started:
                    task.last_status = "failed"
                    db.commit()
                    logger.info("Reverted pre_started task %d to 'failed' (status=%s)", task_id, task.status)
                return

            # Update task metadata before starting
            # If queue_runner already set last_status='running', skip this update
            task.last_run_time = started_at
            if not pre_started:
                task.last_status = "running"
            db.commit()

            # Create running log entry (will be updated on completion)
            running_log = SyncLog(
                task_id=task_id,
                started_at=started_at,
                status="running",
            )
            db.add(running_log)
            db.commit()

            def _output_cb(line: str) -> None:
                """Track layer progress, append to stream buffer, call callback."""
                match = _COPYING_BLOB_RE.search(line)
                if match:
                    digest = match.group(1).lower()
                    with _state_lock:
                        progress = _sync_progress.get(task_id)
                        if progress is not None and digest not in progress["started"]:
                            now = time.monotonic()
                            progress["started"][digest] = now
                            progress["cum_bytes"] += progress["blob_sizes"].get(digest, 0)
                            progress["history"].append((now, progress["cum_bytes"]))
                with _stream_lock:
                    buf = _stream_buffers.get(task_id)
                    if buf is not None:
                        buf.append(line)
                    else:
                        logger.warning("Stream buffer not found for task %d", task_id)
                if on_output:
                    on_output(line)

            # Create stream buffer before starting
            create_stream_buffer(task_id)

            # Best-effort metadata probe for the progress UI. Runs before the
            # copy so the denominator (layer count) is known early. Failure
            # (unknown registry, timeout, non-JSON) simply means no progress
            # display; CancelledError propagates untouched.
            try:
                metadata = await inspect_image_metadata(
                    task.source_image,
                    tls_verify=task.src_tls_verify,
                )
            except Exception:
                logger.debug("Metadata probe failed for task %d", task_id, exc_info=True)
                metadata = None
            if metadata:
                _sync_progress[task_id] = {
                    **metadata,
                    "started": {},
                    "cum_bytes": 0,
                    "history": [(time.monotonic(), 0)],
                }
                logger.info(
                    "Task %d progress tracking: %d layers, %d bytes, %s",
                    task_id, metadata["layers_total"], metadata["size_bytes"],
                    ",".join(metadata["architectures"]) or "unknown arch",
                )

            result = await sync_image(
                source=task.source_image,
                target=task.target_image,
                src_tls_verify=task.src_tls_verify,
                dest_tls_verify=task.dest_tls_verify,
                on_output=_output_cb,
            )

            # Update task metadata
            task.last_run_time = result.started_at
            task.last_status = "success" if result.success else "failed"
            if result.success:
                task.result_json = None
            else:
                task.result_json = json.dumps(
                    {"success": False, "error": result.error or "镜像同步失败"},
                    ensure_ascii=False,
                )
            db.commit()

            # Update running log to completed
            running_log.finished_at = result.finished_at
            running_log.status = "success" if result.success else "failed"
            running_log.output = result.output
            running_log.error = result.error
            db.commit()

            # Send webhook notification on failure
            if not result.success and settings.WEBHOOK_URL:
                await _send_webhook(task, running_log)

            logger.info(
                "Task %d sync completed: %s", task_id,
                "success" if result.success else "failed",
            )

        except asyncio.CancelledError:
            # CancelledError is BaseException subclass (Python 3.9+),
            # not caught by `except Exception`. Must handle explicitly.
            cancelled = _is_cancel_requested(task_id)
            status = "cancelled" if cancelled else "failed"
            error = "Task cancelled by user" if cancelled else "Task cancelled (service shutdown)"
            logger.warning("Task %d sync was cancelled (requested=%s)", task_id, cancelled)
            # Persist final state using a fresh DB session
            # (original session may be in a bad state)
            _persist_task_state(task_id, status, error)
            # Re-raise CancelledError so it propagates correctly
            raise

        except BaseException as exc:
            # Catch all remaining non-Exception base exceptions
            logger.exception("Unexpected error during sync of task %d: %s", task_id, exc)
            _persist_task_state(task_id, "failed", str(exc))
        finally:
            # Always clean up resources
            clear_stream_buffer(task_id)
            with _state_lock:
                _sync_progress.pop(task_id, None)
            db.close()

            # ── Release Slot ───────────────────────────────────────
            with _running_tasks_lock:
                _running_tasks.pop(task_id, None)

            logger.info(
                "Task %d released sync slot (now running: %d)",
                task_id, get_running_count()
            )


def _revert_pre_started(task_id: int) -> None:
    """Revert a pre_started task from 'running' back to 'queued' in DB.

    Called when execute_sync returns early (duplicate check, task not found, etc.)
    and the queue runner had already set last_status='running' in DB.
    Without this revert, the task would stay stuck as 'running' forever.
    Active tasks go back to 'queued' so the queue runner re-dispatches them;
    paused/inactive tasks get an empty state since they must not be dispatched.
    """
    recovery_db = SessionLocal()
    try:
        recovery_task = recovery_db.get(SyncTask, task_id)
        if recovery_task and recovery_task.last_status == "running":
            recovery_task.last_status = "queued" if recovery_task.status == "active" else ""
            recovery_db.commit()
            logger.info("Reverted pre_started task %d to '%s'", task_id, recovery_task.last_status)
    except Exception:
        logger.exception("Failed to revert pre_started task %d", task_id)
    finally:
        recovery_db.close()


def _persist_task_state(task_id: int, status: str, error: str, *, phase: str | None = None) -> None:
    """Persist a final task state using a fresh DB session (recovery paths).

    Used when an execution is cancelled or crashes, after the original
    session may be unusable. Idempotent - safe to call multiple times.
    ``phase`` lets artifact operations override the phase they stopped in
    (e.g. "cancelled") without changing legacy sync-task behaviour.
    """
    db = SessionLocal()
    try:
        task = db.get(SyncTask, task_id)
        if task:
            task.last_status = status
            if phase is not None:
                task.phase = phase
            if status in {"failed", "cancelled"}:
                payload: dict = {"success": False, "error": error or "任务执行失败"}
                if status == "cancelled":
                    payload["cancelled"] = True
                task.result_json = json.dumps(payload, ensure_ascii=False)
            db.commit()

        running_log = db.query(SyncLog).filter(
            SyncLog.task_id == task_id,
            SyncLog.status == "running",
        ).first()
        if running_log:
            running_log.status = status
            running_log.finished_at = datetime.now(timezone.utc)
            running_log.error = error
            db.commit()
    except Exception:
        logger.exception("Failed to persist final state for task %d", task_id)
    finally:
        db.close()


async def _send_webhook(task: SyncTask, log: SyncLog) -> None:
    """Send a failure notification to the configured webhook URL."""
    import aiohttp

    payload = {
        "event": "sync_failed",
        "task_id": task.id,
        "source_image": task.source_image,
        "target_image": task.target_image,
        "error": log.error,
        "time": log.finished_at.isoformat() if log.finished_at else None,
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                settings.WEBHOOK_URL,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=settings.WEBHOOK_TIMEOUT),
            ) as resp:
                if resp.status < 400:
                    logger.info("Webhook notification sent for task %d", task.id)
                else:
                    logger.warning("Webhook returned %d for task %d", resp.status, task.id)
    except Exception as exc:
        logger.error("Failed to send webhook for task %d: %s", task.id, exc)
# ── Generic artifact operations ─────────────────────────────────


class OperationContext:
    """Small, testable bridge between an artifact handler and execution state.

    Handlers may be async or delegate blocking work to a thread/subprocess.
    They use this context for logs, progress and short DB writes; all final
    state, logs, webhooks and cancellation persistence stay in execution.py.
    """

    def __init__(self, task_id: int):
        self.task_id = task_id
        self.SessionLocal = SessionLocal
        self._lines: list[str] = []
        self._persisted_lines = 0
        self.log_persist_failures = 0
        self.last_log_persist_error: str | None = None

    def emit(self, line: object) -> None:
        text = str(line).rstrip()
        if not text:
            return
        self._lines.append(text)
        with _stream_lock:
            buf = _stream_buffers.get(self.task_id)
            if buf is not None:
                buf.append(text)
        # SSE reads the in-memory buffer, but GET /logs reads the SyncLog row.
        # Mirror what has been emitted so far into the running row so opening
        # the task inspector immediately shows the start/stage lines. The final
        # full output is still overwritten by _execute_operation_locked.
        self._persist_running_log()

    @property
    def lines(self) -> list[str]:
        return self._lines

    @staticmethod
    def _render_output(lines: list[str]) -> str:
        return "\n".join(lines[-2000:])[-100000:]

    def _persist_running_log(self) -> None:
        """Best-effort mirror of emitted lines into the running SyncLog row.

        Runs for every emitted line (skopeo output and stage messages are
        sparse). Any DB error is swallowed and retried by the next emit: the
        log mirror must never break the operation itself, and the completion
        path writes the authoritative full output again.
        """
        if self._persisted_lines >= len(self._lines):
            return
        db = None
        try:
            db = self.SessionLocal()
            running_log = (
                db.query(SyncLog)
                .filter(SyncLog.task_id == self.task_id, SyncLog.status == "running")
                .order_by(SyncLog.id.desc())
                .first()
            )
            if running_log is None:
                return
            running_log.output = self._render_output(self._lines)
            db.commit()
            self._persisted_lines = len(self._lines)
        except Exception as exc:
            self.log_persist_failures += 1
            self.last_log_persist_error = str(exc)[:300]
            # Never let the log mirror break the operation, but make repeated
            # DB failures visible to operators instead of hiding them at debug.
            if self.log_persist_failures == 1 or self.log_persist_failures % 10 == 0:
                logger.warning(
                    "Failed to persist running log for task %d (failures=%d): %s",
                    self.task_id,
                    self.log_persist_failures,
                    self.last_log_persist_error,
                    exc_info=True,
                )
            try:
                if db is not None:
                    db.rollback()
            except Exception:
                pass
        finally:
            if db is not None:
                db.close()

    def update_task(self, **fields) -> None:
        db = self.SessionLocal()
        try:
            task = db.get(SyncTask, self.task_id)
            if not task:
                return
            for key, value in fields.items():
                if hasattr(task, key):
                    setattr(task, key, value)
            db.commit()
        except Exception:
            logger.exception("Failed to update operation progress for task %d", self.task_id)
        finally:
            db.close()
        self._persist_running_log()

    def session(self):
        return self.SessionLocal()


async def _dispatch_operation(task: SyncTask, ctx: OperationContext) -> dict:
    kind = (task.kind or "image_sync").strip()
    if kind == "model_pull":
        from app.features.models.operations import run_model_pull
        return await run_model_pull(task, ctx)
    if kind == "model_verify":
        from app.features.models.operations import run_model_verify
        return await run_model_verify(task, ctx)
    if kind == "image_bundle_export":
        from app.features.images.bundle_operations import run_image_bundle_export
        return await run_image_bundle_export(task, ctx)
    raise RuntimeError(f"未知的制品任务类型：{kind}")


async def execute_operation(task_id: int, pre_started: bool = False, force: bool = True) -> None:
    """Execute a non-skopeo artifact task (model pull/verify, bundle export)."""
    ownership = {"acquired": False}
    register_execution(task_id)
    try:
        try:
            await _execute_operation_locked(task_id, pre_started=pre_started, force=force, ownership=ownership)
        except asyncio.CancelledError:
            cancelled = _is_cancel_requested(task_id)
            status = "cancelled" if cancelled else "failed"
            error = "Task cancelled by user" if cancelled else "Task cancelled (service shutdown)"
            _persist_task_state(task_id, status, error, phase=status)
            raise
    finally:
        unregister_execution(task_id)
        # Only the invocation that actually acquired this task may consume its
        # one-time token. A duplicate dispatch returning early must not pop the
        # token while the real worker is still using it.
        if ownership["acquired"]:
            try:
                from app.features.models.tokens import pop as pop_token
                pop_token(task_id)
            except Exception:
                pass


async def _execute_operation_locked(
    task_id: int,
    *,
    pre_started: bool,
    force: bool,
    ownership: dict | None = None,
) -> None:
    with _running_tasks_lock:
        if task_id in _running_tasks:
            if pre_started and get_active_task(task_id) is asyncio.current_task():
                _revert_pre_started(task_id)
            return
        started_at = datetime.now(timezone.utc)
        _running_tasks[task_id] = started_at
    if ownership is not None:
        ownership["acquired"] = True

    db = SessionLocal()
    ctx: OperationContext | None = None
    try:
        task = db.get(SyncTask, task_id)
        if not task:
            if pre_started:
                _revert_pre_started(task_id)
            return
        if not force and task.status != "active":
            if pre_started:
                _revert_pre_started(task_id)
            return
        task.last_run_time = started_at
        if not pre_started:
            task.last_status = "running"
        task.phase = "starting"
        task.progress_current = 0
        task.progress_total = 0
        task.progress_unit = None
        task.speed_bps = 0
        task.eta_seconds = None
        db.commit()
        running_log = SyncLog(task_id=task_id, started_at=started_at, status="running")
        db.add(running_log)
        db.commit()
        create_stream_buffer(task_id)
        ctx = OperationContext(task_id)
        kind = (task.kind or "image_sync").strip()
        ctx.emit(f"[mirrorx] 开始任务 #{task.id} · {kind}")

        result = await _dispatch_operation(task, ctx)
        success = bool(result.get("success"))
        error = str(result.get("error") or "")[:2000]
        result_data = result.get("result")
        log_failures = int(getattr(ctx, "log_persist_failures", 0) or 0)
        if log_failures > 0:
            enriched = dict(result_data) if isinstance(result_data, dict) else {}
            enriched["log_persistence_failures"] = log_failures
            enriched["log_warning"] = (
                f"运行日志持久化失败 {log_failures} 次，任务日志可能不完整；请检查数据库连接/存储后重试。"
            )
            result_data = enriched

        db.refresh(task)
        finished_at = datetime.now(timezone.utc)
        task.last_run_time = started_at
        task.last_status = "success" if success else "failed"
        task.phase = "completed" if success else "failed"
        task.speed_bps = 0
        task.eta_seconds = None
        if result_data is not None:
            try:
                task.result_json = json.dumps(result_data, ensure_ascii=False)
            except (TypeError, ValueError):
                task.result_json = None
        elif success:
            task.result_json = None
        if not success:
            payload = dict(result_data) if isinstance(result_data, dict) else {}
            payload["success"] = False
            payload["error"] = error or str(payload.get("error") or "任务执行失败")
            try:
                task.result_json = json.dumps(payload, ensure_ascii=False)
            except (TypeError, ValueError):
                task.result_json = json.dumps({"success": False, "error": error or "任务执行失败"}, ensure_ascii=False)
        db.commit()
        running_log.finished_at = finished_at
        running_log.status = "success" if success else "failed"
        running_log.output = ctx._render_output(ctx.lines)
        running_log.error = "" if success else error
        db.commit()
        if not success:
            ctx.emit(f"[mirrorx] 任务失败：{error[:500]}")
        if not success and settings.WEBHOOK_URL:
            await _send_webhook(task, running_log)
    except asyncio.CancelledError:
        cancelled = _is_cancel_requested(task_id)
        status = "cancelled" if cancelled else "failed"
        error = "Task cancelled by user" if cancelled else "Task cancelled (service shutdown)"
        _persist_task_state(task_id, status, error, phase=status)
        raise
    except BaseException as exc:
        logger.exception("Unexpected error in operation task %d", task_id)
        _persist_task_state(task_id, "failed", str(exc)[:1000], phase="failed")
    finally:
        clear_stream_buffer(task_id)
        db.close()
        with _running_tasks_lock:
            _running_tasks.pop(task_id, None)
