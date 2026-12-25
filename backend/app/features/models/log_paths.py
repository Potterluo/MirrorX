"""Paths for local model-worker logs (stored under STATE_DIR, not DB_PATH)."""
from __future__ import annotations

from pathlib import Path

from app.config import settings


def worker_logs_dir() -> Path:
    return Path(settings.STATE_DIR).resolve() / "logs"


def worker_log_path(task_id: int) -> Path:
    return worker_logs_dir() / f"model-{int(task_id)}.log"
