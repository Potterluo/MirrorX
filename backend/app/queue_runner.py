"""Queue runner - polls queued tasks and starts execution when slots are available.

Runs as an asyncio background task in FastAPI's main event loop.
This is critical - we must share the same event loop as execute_sync()
so the asyncio.Semaphore works correctly across both manual runs and queued runs.

Flow:
  1. User creates/runs task → last_status = 'queued' (DB write only)
  2. Queue runner polls every 5 seconds
  3. Finds queued, active tasks, checks available slots
  4. Updates last_status to 'running' BEFORE dispatch (prevents duplicate dispatch)
  5. Starts execute_sync() for up to available slots
  6. On completion, execute_sync updates last_status to success/failed/cancelled
  7. Queue runner picks up next queued task on next poll

Service restart:
  - All 'queued' tasks (last_status='queued') remain in DB
  - Queue runner resumes polling on startup
  - 'running' tasks from last session are cleaned by lifespan
"""

import asyncio
import logging

from app.database import SessionLocal
from app.models import SyncTask
from app.execution import execute_sync, MAX_CONCURRENT_SYNCS
from app.config import settings

logger = logging.getLogger(__name__)

POLL_INTERVAL = 5  # seconds

_queue_runner_task: asyncio.Task | None = None


async def _poll_loop():
    """Main poll loop - runs forever in FastAPI's event loop."""
    logger.info("Queue runner poll loop started (interval=%ds, max_concurrent=%d)", POLL_INTERVAL, MAX_CONCURRENT_SYNCS)
    while True:
        try:
            await _poll_and_dispatch()
        except Exception:
            logger.exception("Queue runner poll error")
        await asyncio.sleep(POLL_INTERVAL)


async def _poll_and_dispatch():
    """Poll queued tasks from DB and dispatch to execute_sync.

    Key design: we update last_status from 'queued' to 'running' in DB
    BEFORE calling asyncio.create_task. This prevents the next poll cycle
    from reading the same 'queued' status and dispatching the task twice.

    Available slots = MAX_CONCURRENT - DB running count (not just _running_tasks).
    This prevents over-dispatch: tasks pre_started but still waiting for
    semaphore are counted as occupied slots, even though they haven't
    entered _running_tasks yet.
    """
    db = SessionLocal()
    try:
        # Find tasks with last_status='queued', ordered by creation time.
        # Only active tasks are dispatched - a task paused/removed while
        # queued must not start.
        queued_tasks = db.query(SyncTask).filter(
            SyncTask.last_status == "queued",
            SyncTask.status == "active",
        ).order_by(SyncTask.created_at.asc()).all()

        if not queued_tasks:
            return

        # Per-kind quotas let model downloads / integrity checks run alongside
        # image syncs without starving the original 3-slot image lane.
        new_quotas = {
            "model_pull": max(1, int(settings.MODEL_DOWNLOAD_CONCURRENCY or 2)),
            "model_verify": max(1, int(settings.MODEL_VERIFY_CONCURRENCY or 1)),
            "image_bundle_export": max(1, int(settings.IMAGE_BUNDLE_CONCURRENCY or 1)),
        }
        image_quota = max(1, int(settings.IMAGE_SYNC_CONCURRENCY or MAX_CONCURRENT_SYNCS))
        running_rows = db.query(SyncTask.kind, SyncTask.last_status).filter(SyncTask.last_status == "running").all()
        running_image = 0
        running_new = {kind: 0 for kind in new_quotas}
        for row_kind, _ in running_rows:
            if row_kind in running_new:
                running_new[row_kind] += 1
            else:
                running_image += 1

        to_start: list[SyncTask] = []
        for task in queued_tasks:
            kind = task.kind or "image_sync"
            if kind in new_quotas:
                if running_new[kind] >= new_quotas[kind]:
                    continue
                running_new[kind] += 1
            else:
                if running_image >= image_quota:
                    continue
                running_image += 1
            to_start.append(task)
        if not to_start:
            return

        # Update DB status first — prevents duplicate dispatch on overlap.
        for task in to_start:
            task.last_status = "running"

        db.commit()

        # Now dispatch — these tasks are already 'running' in DB
        for task in to_start:
            if task.task_type == "repo":
                from app.features.sync.repo_sync import run_repo_sync
                from app.execution import is_force_full_requested
                force = is_force_full_requested(task.id)
                logger.info("Queue runner: dispatching repo sync task %d (%s, force_full=%s)", task.id, task.source_repo, force)
                asyncio.create_task(run_repo_sync(task.id, force_full=force))
            elif (task.kind or "image_sync") in new_quotas:
                from app.execution import execute_operation
                logger.info("Queue runner: dispatching artifact task %d (kind=%s)", task.id, task.kind)
                asyncio.create_task(execute_operation(task.id, pre_started=True))
            else:
                logger.info("Queue runner: dispatching task %d (%s -> %s)", task.id, task.source_image, task.target_image)
                asyncio.create_task(execute_sync(task.id, force=True, pre_started=True))

        remaining = len(queued_tasks) - len(to_start)
        if remaining > 0:
            logger.info("Queue runner: dispatched %d, %d still queued", len(to_start), remaining)
        else:
            logger.info("Queue runner: dispatched %d tasks", len(to_start))
    finally:
        db.close()


def start_queue_runner():
    """Start the queue runner as an asyncio background task in the main loop.

    Called from lifespan - must be called within an async context
    so we can get the running event loop.
    """
    global _queue_runner_task
    loop = asyncio.get_running_loop()
    _queue_runner_task = loop.create_task(_poll_loop())
    logger.info("Queue runner background task created")


async def stop_queue_runner():
    """Stop the queue runner background task and wait for cancellation."""
    global _queue_runner_task
    if _queue_runner_task:
        _queue_runner_task.cancel()
        try:
            await _queue_runner_task
        except asyncio.CancelledError:
            pass
        _queue_runner_task = None
        logger.info("Queue runner stopped")
