"""Regression coverage for GitHub issues #3-#10."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError
from starlette.requests import Request

from app import database, execution, main
from app.config import settings
from app.features.images import bundle_service
from app.features.models import worker
from app.models import RegistryImage, SyncTask
from app.pagination import resolve_pagination


def _task(db, **overrides) -> SyncTask:
    values = dict(
        source_image="org/demo",
        target_image="/mnt/model/demo",
        schedule="",
        task_type="once",
        status="active",
        last_status="queued",
        src_tls_verify=True,
        dest_tls_verify=True,
        kind="model_pull",
        spec_json=json.dumps({}),
        phase="queued",
    )
    values.update(overrides)
    task = SyncTask(**values)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def test_pagination_resolver_accepts_canonical_and_legacy_and_rejects_conflicts():
    canonical = resolve_pagination(page=2, page_size=10)
    assert (canonical.page, canonical.page_size, canonical.offset, canonical.skip, canonical.limit) == (2, 10, 10, 10, 10)
    legacy = resolve_pagination(skip=20, limit=10)
    assert (legacy.page, legacy.page_size, legacy.offset) == (3, 10, 20)
    mixed = resolve_pagination(page=2, limit=10)
    assert mixed.offset == 10 and mixed.page_size == 10
    with pytest.raises(HTTPException) as exc:
        resolve_pagination(page=2, skip=5)
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        resolve_pagination(page_size=10, limit=20)
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        resolve_pagination(page_size=1001)
    assert exc.value.status_code == 422


def test_tasks_and_models_list_accept_both_pagination_styles(client, db_session):
    ids = [_task(db_session).id for _ in range(3)]
    canonical = client.get("/api/tasks", params={"page": 2, "page_size": 2})
    assert canonical.status_code == 200
    payload = canonical.json()
    assert payload["total"] == 3
    assert payload["page"] == 2 and payload["page_size"] == 2
    assert payload["skip"] == 2 and payload["limit"] == 2
    assert len(payload["items"]) == 1
    legacy = client.get("/api/tasks", params={"skip": 2, "limit": 2}).json()
    assert [item["id"] for item in legacy["items"]] == [item["id"] for item in payload["items"]]
    assert client.get("/api/tasks", params={"page": 1, "skip": 1}).status_code == 422

    models = client.get("/api/models", params={"page": 2, "page_size": 5})
    assert models.status_code == 200
    assert models.json()["page"] == 2 and models.json()["page_size"] == 5
    models_legacy = client.get("/api/models", params={"skip": 5, "limit": 5})
    assert models_legacy.status_code == 200
    assert models_legacy.json()["page"] == 2 and models_legacy.json()["page_size"] == 5
    assert client.get("/api/models", params={"page_size": 10, "limit": 20}).status_code == 422
    assert client.get("/api/models", params={"page_size": 1001}).status_code == 422


def test_registry_images_paginate_and_total_is_filtered_count(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", "good.example.com")
    rows = [
        ("good.example.com", "models/qwen", "latest"),
        ("good.example.com", "models/qwen", "v1"),
        ("good.example.com", "models/vllm", "v2"),
        ("good.example.com", "models/vllm", "latest"),
        ("good.example.com", "other/app", "latest"),
        ("good.example.com", "build/cache", "latest"),
    ]
    for registry, repo, tag in rows:
        db_session.add(
            RegistryImage(
                registry=registry,
                repository=repo,
                tag=tag,
                source="catalog",
                last_seen_at=datetime.now(timezone.utc),
            )
        )
    db_session.add(
        RegistryImage(registry="good.example.com", repository="ignored/known", tag="v9", source="known")
    )
    db_session.commit()

    first = bundle_service.list_registry_images(db_session, registry="good.example.com", page=1, page_size=2)
    # build/cache is excluded by default, and source=known is not a catalog entry.
    assert first["total"] == 5 and first["pages"] == 3
    assert first["page"] == 1 and first["page_size"] == 2 and len(first["items"]) == 2
    second = bundle_service.list_registry_images(db_session, registry="good.example.com", page=2, page_size=2)
    assert len(second["items"]) == 2 and second["total"] == 5
    assert {item["id"] for item in first["items"]}.isdisjoint(item["id"] for item in second["items"])

    legacy = client.get(
        "/api/registries/good.example.com/images", params={"skip": 2, "limit": 2}
    )
    assert legacy.status_code == 200
    assert legacy.json()["total"] == 5 and legacy.json()["page"] == 2

    filtered = client.get(
        "/api/registries/good.example.com/images",
        params={"q": "VLLM", "page": 1, "page_size": 1},
    ).json()
    assert filtered["total"] == 2 and filtered["pages"] == 2
    assert len(filtered["items"]) == 1
    assert client.get(
        "/api/registries/good.example.com/images", params={"q": "vllm", "page": 2, "page_size": 1}
    ).json()["items"][0]["tag"] == "v2"
    assert client.get(
        "/api/registries/good.example.com/images", params={"page_size": 1, "limit": 2}
    ).status_code == 422


@pytest.mark.asyncio
async def test_failed_and_cancelled_tasks_expose_result(client, db_session, monkeypatch):
    task = _task(db_session)

    async def fake_dispatch(task_obj, ctx):
        return {"success": False, "error": "upstream timeout"}

    monkeypatch.setattr(execution, "_dispatch_operation", fake_dispatch)
    await execution.execute_operation(task.id)
    failed = client.get(f"/api/tasks/{task.id}").json()
    assert failed["last_status"] == "failed"
    assert failed["result"] == {"success": False, "error": "upstream timeout"}

    cancelled = _task(db_session)
    execution._persist_task_state(cancelled.id, "cancelled", "任务已取消", phase="cancelled")
    result = client.get(f"/api/tasks/{cancelled.id}").json()
    assert result["last_status"] == "cancelled"
    assert result["result"]["success"] is False
    assert result["result"]["cancelled"] is True
    assert result["result"]["error"] == "任务已取消"

def test_hf_error_classification_not_found_wins_and_gated_is_narrow():
    not_found = worker._friendly_error(
        Exception("Repository Not Found for url: https://huggingface.co/org/missing. cannot be accessed"),
        "huggingface",
        None,
    )
    assert "不存在" in not_found and "受限仓库" not in not_found
    gated = worker._friendly_error(
        Exception("403 Forbidden: this repository is a gated repo, awaiting a review"),
        "huggingface",
        None,
    )
    assert "受限仓库" in gated
    auth = worker._friendly_error(Exception("401 Client Error: invalid token"), "huggingface", None)
    assert "身份验证失败" in auth
    xet = worker._friendly_error(Exception("Xet storage is enabled for this repo, but the endpoint failed"), "huggingface", None)
    assert "Xet" in xet and "MODEL_HF_DISABLE_XET" in xet


def test_historical_failed_tasks_are_backfilled_from_last_log(db_session):
    from app.models import SyncLog

    task = _task(db_session, last_status="failed", phase="failed")
    db_session.add(SyncLog(task_id=task.id, status="failed", error="old upstream failure"))
    db_session.commit()
    assert main.backfill_failed_task_results(db_session) == 1
    db_session.expire_all()
    row = db_session.get(SyncTask, task.id)
    assert row.result == {"success": False, "error": "old upstream failure"}
    assert main.backfill_failed_task_results(db_session) == 0


def test_hf_worker_xet_default_is_off_and_can_be_enabled(tmp_path, monkeypatch):
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    monkeypatch.setenv("HF_HUB_DISABLE_XET", "seed")
    seen: list[str | None] = []

    def fake_metadata(config):
        seen.append(__import__("os").environ.get("HF_HUB_DISABLE_XET"))
        return 0, 0

    monkeypatch.setattr(worker, "_hf_metadata", fake_metadata)
    monkeypatch.setattr(worker, "_hf_download", lambda config: str(model_dir))
    base = {
        "provider": "huggingface",
        "repo_id": "org/demo",
        "revision": "main",
        "local_dir": str(model_dir),
        "endpoints": ["https://hf-mirror.com"],
    }
    events: list[dict] = []
    assert worker.run_worker(dict(base), events.append) == 0
    assert seen == ["1"]
    assert worker.run_worker({**base, "disable_xet": False}, events.append) == 0
    assert seen == ["1", "0"]


def test_network_filesystem_detection_warning_and_db_error_message(client, monkeypatch):
    mounts = "server:/export /app/db nfs4 rw,relatime 0 0\noverlay / overlay rw 0 0\n"
    assert database.filesystem_for_path("/app/db/sync.db", mounts) == "nfs4"
    assert database.filesystem_for_path("/app/data/image-store", mounts) == "overlay"
    monkeypatch.setattr(database, "filesystem_for_path", lambda path: "nfs4")
    messages: list[str] = []
    monkeypatch.setattr(database.logger, "warning", lambda message, *args: messages.append(str(message) % args))
    database.warn_if_network_database("/app/db/sync.db")
    assert any("SQLITE NETWORK STORAGE WARNING" in message for message in messages)
    assert database.db_runs_on_network_filesystem()
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/api/tasks",
        "headers": [],
        "query_string": b"",
        "server": ("test", 80),
        "scheme": "http",
        "root_path": "",
        "path_params": {},
    })
    request.state.request_id = "test-request"
    original = Exception("disk I/O error")
    response = asyncio.run(main.generic_exception_handler(request, OperationalError("SELECT 1", None, original)))
    assert response.status_code == 503
    payload = json.loads(response.body)
    assert payload["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "NFS" in payload["error"]["message"]


@pytest.mark.asyncio
async def test_running_log_persistence_failures_warn_and_appear_in_result(client, db_session, monkeypatch):
    task = _task(db_session)

    class BrokenSessionFactory:
        def __call__(self):
            raise RuntimeError("log database unavailable")

    async def fake_dispatch(task_obj, ctx):
        ctx.SessionLocal = BrokenSessionFactory()
        ctx.emit("progress line one")
        ctx.emit("progress line two")
        return {"success": False, "error": "upstream failed"}

    warnings: list[str] = []
    monkeypatch.setattr(
        execution.logger,
        "warning",
        lambda message, *args, **kwargs: warnings.append(str(message) % args),
    )
    monkeypatch.setattr(execution, "_dispatch_operation", fake_dispatch)
    await execution.execute_operation(task.id)

    payload = client.get(f"/api/tasks/{task.id}").json()
    assert payload["last_status"] == "failed" and payload["result"]["error"] == "upstream failed"
    assert payload["result"]["log_persistence_failures"] == 2
    assert "日志持久化失败 2 次" in payload["result"]["log_warning"]
    assert any("Failed to persist running log" in line for line in warnings)
