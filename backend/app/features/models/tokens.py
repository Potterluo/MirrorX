"""Short-lived in-memory store for per-task model provider tokens.

Tokens are never persisted to SQLite, logs, task specs or manifests.
"""
from __future__ import annotations

import threading

_lock = threading.Lock()
_tokens: dict[int, str] = {}


def put(task_id: int, token: str | None) -> None:
    if not token:
        return
    with _lock:
        _tokens[int(task_id)] = token


def get(task_id: int) -> str | None:
    with _lock:
        return _tokens.get(int(task_id))


def pop(task_id: int) -> str | None:
    with _lock:
        return _tokens.pop(int(task_id), None)
