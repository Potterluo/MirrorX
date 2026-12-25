"""Extra backend guard tests for artifact queues, execution and security.

This file intentionally uses only mocks for SDK / skopeo / subprocess work; no
test here requires outbound network access or a real skopeo binary.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from app import execution, queue_runner
from app.config import settings
from app.database import Base
from app.execution import OperationContext, get_active_task
from app.features.images import bundle_operations as image_ops
from app.features.images import bundle_service as image_service
from app.features.images.bundle_schemas import ImageExportRequest
from app.features.models import integrity, operations as model_ops, service as model_service, tokens
from app.features.models.orm import ModelAsset
from app.features.models.schemas import ModelDownloadRequest
from app.features.models.worker import PREFIX
from app.features.tasks.service import TaskService
from app.models import SyncLog, SyncTask

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def artifact_root(tmp_path, monkeypatch):
    model_root = tmp_path / "model"
    model_root.mkdir()
    store = tmp_path / "image-store"
    store.mkdir()
    monkeypatch.setattr(settings, "MODEL_ROOT", str(model_root))
    monkeypatch.setattr(settings, "IMAGE_STORE_PATH", str(store))
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "test-artifacts.db"))
    monkeypatch.setattr(settings, "STATE_DIR", str(tmp_path / "state"))
    return model_root, store


def _mk_task(
    db,
    *,
    kind: str = "model_pull",
    spec: dict | None = None,
    source_image: str = "org/demo",
    target_image: str = "/mnt/model/demo",
    task_type: str = "once",
    status: str = "active",
    last_status: str = "queued",
    created_at: datetime | None = None,
) -> SyncTask:
    task = SyncTask(
        source_image=source_image,
        target_image=target_image,
        schedule="",
        task_type=task_type,
        status=status,
        last_status=last_status,
        src_tls_verify=True,
        dest_tls_verify=True,
        kind=kind,
        spec_json=json.dumps(spec or {}, ensure_ascii=False),
        phase="queued" if last_status == "queued" else "completed",
    )
    if created_at is not None:
        task.created_at = created_at
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _queue_quotas(monkeypatch, *, download=2, verify=1, bundle=1, image=3):
    monkeypatch.setattr(settings, "MODEL_DOWNLOAD_CONCURRENCY", download)
    monkeypatch.setattr(settings, "MODEL_VERIFY_CONCURRENCY", verify)
    monkeypatch.setattr(settings, "IMAGE_BUNDLE_CONCURRENCY", bundle)
    monkeypatch.setattr(settings, "IMAGE_SYNC_CONCURRENCY", image)


def _queue_fakes(monkeypatch):
    calls: list[tuple[str, int, bool]] = []

    async def fake_operation(task_id, *args, **kwargs):
        calls.append(("operation", task_id, bool(kwargs.get("pre_started"))))

    async def fake_sync(task_id, *args, **kwargs):
        calls.append(("sync", task_id, bool(kwargs.get("pre_started"))))

    monkeypatch.setattr(execution, "execute_operation", fake_operation)
    monkeypatch.setattr(execution, "execute_sync", fake_sync)
    monkeypatch.setattr(queue_runner, "execute_sync", fake_sync)
    return calls


@pytest.mark.asyncio
async def test_queue_runner_dispatches_artifact_kinds_with_independent_quotas(db_session, monkeypatch):
    _queue_quotas(monkeypatch)
    base = datetime.now(timezone.utc)
    for _ in range(3):
        _mk_task(db_session, kind="image_sync", last_status="running", created_at=base - timedelta(seconds=30))

    queued_image = _mk_task(db_session, kind="image_sync", created_at=base)
    pulls = [
        _mk_task(db_session, kind="model_pull", spec={"provider": "huggingface", "repo_id": f"org/m{i}", "dir_name": f"m{i}"}, created_at=base + timedelta(seconds=1 + i))
        for i in range(3)
    ]
    verifies = [
        _mk_task(db_session, kind="model_verify", spec={"model_id": f"public:m{i}"}, created_at=base + timedelta(seconds=10 + i))
        for i in range(2)
    ]
    exports = [
        _mk_task(db_session, kind="image_bundle_export", spec={"source_image": "docker.io/library/nginx:latest"}, created_at=base + timedelta(seconds=20 + i))
        for i in range(2)
    ]
    paused = _mk_task(db_session, kind="model_verify", status="paused", created_at=base + timedelta(seconds=30))

    calls = _queue_fakes(monkeypatch)
    await queue_runner._poll_and_dispatch()
    await asyncio.sleep(0.02)

    db_session.expire_all()
    rows = {row.id: row for row in db_session.query(SyncTask).all()}
    # Image lane is full: it must not consume any model quota and the queued image task stays queued.
    assert rows[queued_image.id].last_status == "queued"
    # Downloads: 2 slots, independent from the full image lane.
    assert [rows[p.id].last_status for p in pulls] == ["running", "running", "queued"]
    # Verify: 1 slot; second stays queued.
    assert [rows[v.id].last_status for v in verifies] == ["running", "queued"]
    # Bundle export: 1 slot; second stays queued.
    assert [rows[e.id].last_status for e in exports] == ["running", "queued"]
    # Paused task must never be dispatched.
    assert rows[paused.id].last_status == "queued"
    assert {kind for kind, _, _ in calls} == {"operation"}
    assert {task_id for _, task_id, _ in calls} == {pulls[0].id, pulls[1].id, verifies[0].id, exports[0].id}
    assert all(pre_started for _, _, pre_started in calls)

    # A second poll must not duplicate already running artifact tasks.
    before = len(calls)
    await queue_runner._poll_and_dispatch()
    await asyncio.sleep(0.01)
    assert len(calls) == before


@pytest.mark.asyncio
async def test_queue_runner_keeps_existing_three_image_slot_behaviour(db_session, monkeypatch):
    _queue_quotas(monkeypatch, image=3)
    base = datetime.now(timezone.utc)
    queued = [_mk_task(db_session, kind="image_sync", created_at=base + timedelta(seconds=i)) for i in range(5)]
    calls = _queue_fakes(monkeypatch)

    await queue_runner._poll_and_dispatch()
    await asyncio.sleep(0.02)
    db_session.expire_all()
    rows = {row.id: row for row in db_session.query(SyncTask).all()}
    assert [rows[task.id].last_status for task in queued] == ["running", "running", "running", "queued", "queued"]
    assert len(calls) == 3 and all(kind == "sync" and pre_started for kind, _, pre_started in calls)

    await queue_runner._poll_and_dispatch()
    await asyncio.sleep(0.01)
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_execute_operation_success_writes_state_logs_and_clears_token(db_session, monkeypatch):
    task = _mk_task(db_session, kind="model_pull")
    tokens.put(task.id, "exec-secret")

    async def fake_dispatch(task_obj, ctx):
        ctx.emit("handler line")
        ctx.update_task(phase="downloading", progress_current=3, progress_total=10)
        return {"success": True, "result": {"answer": 42}}

    monkeypatch.setattr(execution, "_dispatch_operation", fake_dispatch)
    await execution.execute_operation(task.id, pre_started=True)

    db_session.expire_all()
    row = db_session.get(SyncTask, task.id)
    assert row.last_status == "success"
    assert row.phase == "completed"
    assert row.result == {"answer": 42}
    assert row.progress_current == 3 and row.progress_total == 10
    log = db_session.query(SyncLog).filter(SyncLog.task_id == task.id).one()
    assert log.status == "success" and "handler line" in (log.output or "")
    assert tokens.get(task.id) is None
    assert get_active_task(task.id) is None


@pytest.mark.asyncio
async def test_execute_operation_failure_and_exception_persist_failed_state(db_session, monkeypatch):
    failed = _mk_task(db_session, kind="model_verify")

    async def fake_failure(task_obj, ctx):
        ctx.emit("will fail")
        return {"success": False, "error": "upstream exploded"}

    monkeypatch.setattr(execution, "_dispatch_operation", fake_failure)
    tokens.put(failed.id, "failure-secret")
    await execution.execute_operation(failed.id, pre_started=True)
    db_session.expire_all()
    row = db_session.get(SyncTask, failed.id)
    assert row.last_status == "failed" and row.phase == "failed"
    log = db_session.query(SyncLog).filter(SyncLog.task_id == failed.id).one()
    assert log.status == "failed" and "upstream exploded" in (log.error or "")
    assert tokens.get(failed.id) is None

    crashed = _mk_task(db_session, kind="model_pull")

    async def fake_crash(task_obj, ctx):
        raise RuntimeError("handler crashed")

    monkeypatch.setattr(execution, "_dispatch_operation", fake_crash)
    tokens.put(crashed.id, "crash-secret")
    await execution.execute_operation(crashed.id, pre_started=True)
    db_session.expire_all()
    row = db_session.get(SyncTask, crashed.id)
    assert row.last_status == "failed"
    log = db_session.query(SyncLog).filter(SyncLog.task_id == crashed.id).one()
    assert log.status == "failed" and "handler crashed" in (log.error or "")
    assert tokens.get(crashed.id) is None


@pytest.mark.asyncio
async def test_execute_operation_cancellation_persists_cancelled_and_clears_token(db_session, monkeypatch):
    task = _mk_task(db_session, kind="model_pull", last_status="running")
    tokens.put(task.id, "cancel-secret")
    started = asyncio.Event()

    async def fake_dispatch(task_obj, ctx):
        started.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(execution, "_dispatch_operation", fake_dispatch)
    runner = asyncio.create_task(execution.execute_operation(task.id, pre_started=True))
    await asyncio.wait_for(started.wait(), timeout=2)
    assert get_active_task(task.id) is not None
    assert await execution.cancel_sync(task.id, timeout=2) is True
    await asyncio.gather(runner, return_exceptions=True)

    db_session.expire_all()
    row = db_session.get(SyncTask, task.id)
    assert row.last_status == "cancelled"
    log = db_session.query(SyncLog).filter(SyncLog.task_id == task.id).one()
    assert log.status == "cancelled" and "cancelled by user" in (log.error or "")
    assert tokens.get(task.id) is None
    assert get_active_task(task.id) is None


@pytest.mark.asyncio
async def test_duplicate_execute_operation_keeps_owner_registration_and_token(db_session, monkeypatch):
    task = _mk_task(db_session, kind="model_pull", last_status="running")
    tokens.put(task.id, "owner-secret")
    entered = asyncio.Event()
    release = asyncio.Event()
    calls: list[str] = []

    async def fake_dispatch(task_obj, ctx):
        calls.append("run")
        entered.set()
        await release.wait()
        return {"success": True, "result": {"ok": True}}

    monkeypatch.setattr(execution, "_dispatch_operation", fake_dispatch)
    first = asyncio.create_task(execution.execute_operation(task.id, pre_started=True))
    await asyncio.wait_for(entered.wait(), timeout=2)
    active_before = get_active_task(task.id)
    assert active_before is first

    # Simulate a duplicate dispatch while the first execution is still running.
    await execution.execute_operation(task.id, pre_started=True)

    assert get_active_task(task.id) is active_before
    assert tokens.get(task.id) == "owner-secret"
    db_session.expire_all()
    assert db_session.get(SyncTask, task.id).last_status == "running"

    release.set()
    await first
    db_session.expire_all()
    assert db_session.get(SyncTask, task.id).last_status == "success"
    assert tokens.get(task.id) is None
    assert get_active_task(task.id) is None
    assert calls == ["run"]


@pytest.mark.parametrize("action", ["cancel", "pause", "delete"])
def test_queued_model_task_releases_token_when_it_will_not_run(db_session, action):
    task = _mk_task(db_session, kind="model_pull")
    tokens.put(task.id, "queued-secret")
    service = TaskService(db_session)
    if action == "cancel":
        asyncio.run(service.cancel_task(task.id))
    elif action == "pause":
        service.pause_task(task.id)
    else:
        service.delete_task(task.id)
    assert tokens.get(task.id) is None


# ── model worker / manifest / download boundary tests ──────────────────────


class FakeStdout:
    def __init__(self, lines: list[str]):
        self._lines = iter(lines)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            line = next(self._lines)
        except StopIteration:
            raise StopAsyncIteration
        return (line + "\n").encode("utf-8")


class FakeProc:
    def __init__(self, events: list[dict], returncode: int = 0):
        self.stdout = FakeStdout([PREFIX + json.dumps(event, ensure_ascii=False) for event in events])
        self.returncode = None
        self._returncode = returncode
        self.pid = 424242

    async def wait(self):
        self.returncode = self._returncode
        return self._returncode

    def kill(self):
        self.returncode = -1


@pytest.mark.asyncio
async def test_model_pull_writes_manifest_and_cleans_private_config(db_session, artifact_root, monkeypatch):
    model_root, _ = artifact_root
    task = _mk_task(
        db_session,
        kind="model_pull",
        spec={"provider": "huggingface", "repo_id": "org/demo", "revision": "main", "dir_name": "Worker-Demo"},
        target_image=str(model_root / "Worker-Demo"),
    )
    tokens.put(task.id, "worker-secret")
    captured: dict = {}
    events = [
        {"type": "stage", "stage": "metadata"},
        {"type": "meta", "bytes_total": 3, "files_total": 1},
        {"type": "progress", "bytes_downloaded": 2, "bytes_total": 3},
        {"type": "done", "bytes_downloaded": 3, "bytes_total": 3, "files_total": 1},
    ]

    async def fake_exec(*cmd, **kwargs):
        config_path = Path(cmd[cmd.index("--config") + 1])
        captured["config_path"] = config_path
        captured["config"] = json.loads(config_path.read_text(encoding="utf-8"))
        captured["cmd"] = cmd
        return FakeProc(events)

    monkeypatch.setattr(model_ops.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(model_ops, "_integrity", type("I", (), {"bind_model": lambda self, *a, **k: {"file_count": 1}})())
    monkeypatch.setattr(model_ops.model_service, "refresh_one", lambda db, name: None)
    ctx = OperationContext(task.id)
    result = await model_ops.run_model_pull(task, ctx)

    assert result["success"] is True
    assert result["result"]["manifest_written"] is True
    assert (model_root / "Worker-Demo" / ".mirrorx.json").is_file()
    assert captured["config"]["token"] == "worker-secret"
    assert "worker-secret" not in json.dumps(result, ensure_ascii=False)
    assert "worker-secret" not in json.dumps(json.loads(task.spec_json or "{}"), ensure_ascii=False)
    assert "worker-secret" not in "\n".join(ctx.lines)
    assert not captured["config_path"].exists()
    tokens.pop(task.id)


@pytest.mark.asyncio
async def test_model_pull_manifest_failure_keeps_download_successful(db_session, artifact_root, monkeypatch):
    model_root, _ = artifact_root
    task = _mk_task(
        db_session,
        kind="model_pull",
        spec={"provider": "huggingface", "repo_id": "org/demo", "revision": "main", "dir_name": "Manifest-Fail"},
        target_image=str(model_root / "Manifest-Fail"),
    )
    events = [{"type": "done", "bytes_downloaded": 3, "bytes_total": 3, "files_total": 1}]

    async def fake_exec(*cmd, **kwargs):
        return FakeProc(events)

    monkeypatch.setattr(model_ops.asyncio, "create_subprocess_exec", fake_exec)

    def fail_bind(*args, **kwargs):
        raise integrity.IntegrityError("upstream temporarily unavailable", 502)

    monkeypatch.setattr(model_ops._integrity, "bind_model", fail_bind)
    monkeypatch.setattr(model_ops.model_service, "refresh_one", lambda db, name: None)
    ctx = OperationContext(task.id)
    result = await model_ops.run_model_pull(task, ctx)
    assert result["success"] is True
    assert result["result"]["manifest_written"] is False
    assert any("写入失败" in line for line in ctx.lines)
    assert not (model_root / "Manifest-Fail" / integrity.MANIFEST_NAME).exists()


@pytest.mark.asyncio
async def test_model_pull_worker_error_and_nonzero_exit_fail_without_manifest(db_session, artifact_root, monkeypatch):
    model_root, _ = artifact_root
    task = _mk_task(
        db_session,
        kind="model_pull",
        spec={"provider": "huggingface", "repo_id": "org/demo", "revision": "main", "dir_name": "Worker-Error"},
        target_image=str(model_root / "Worker-Error"),
    )
    tokens.put(task.id, "error-secret")
    captured_events: list[list[dict]] = []

    async def fake_exec(*cmd, **kwargs):
        events = captured_events.pop(0)
        return FakeProc(events, returncode=0)

    monkeypatch.setattr(model_ops.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(model_ops._integrity, "bind_model", lambda *a, **k: (_ for _ in ()).throw(AssertionError("manifest should not be attempted")))
    ctx = OperationContext(task.id)

    captured_events.append([{"type": "error", "message": "repo unreachable"}])
    failed = await model_ops.run_model_pull(task, ctx)
    assert failed["success"] is False and "repo unreachable" in failed["error"]

    captured_events.append([{"type": "stage", "stage": "metadata"}])
    exited = await model_ops.run_model_pull(task, ctx)
    assert exited["success"] is False and "退出码 0" in exited["error"]  # no done event is still a failure
    tokens.pop(task.id)


@pytest.mark.asyncio
async def test_model_pull_rejects_traversal_and_unmanaged_targets(db_session, artifact_root):
    model_root, _ = artifact_root
    traversal = _mk_task(
        db_session,
        kind="model_pull",
        spec={"provider": "huggingface", "repo_id": "org/demo", "dir_name": "../escape"},
        target_image=str(model_root.parent / "escape"),
    )
    result = await model_ops.run_model_pull(traversal, OperationContext(traversal.id))
    assert result["success"] is False
    assert not (model_root.parent / "escape").exists()

    unmanaged = model_root / "existing"
    unmanaged.mkdir()
    task = _mk_task(
        db_session,
        kind="model_pull",
        spec={"provider": "huggingface", "repo_id": "org/demo", "dir_name": "existing"},
        target_image=str(unmanaged),
    )
    result = await model_ops.run_model_pull(task, OperationContext(task.id))
    assert result["success"] is False and "拒绝覆盖" in result["error"]
    assert not (unmanaged / ".mirrorx.json").exists()

    assert model_service.refresh_one(db_session, "../escape") is None


def test_read_tail_redacts_token(tmp_path):
    log = tmp_path / "worker.log"
    log.write_text("network failed for token super-secret-token\n", encoding="utf-8")
    tail = model_ops._read_tail(log, token="super-secret-token")
    assert "super-secret-token" not in tail
    assert "***" in tail


@pytest.mark.asyncio
async def test_model_download_rejects_symlink_target(db_session, artifact_root):
    model_root, _ = artifact_root
    outside = model_root.parent / "outside-symlink"
    outside.mkdir()
    link = model_root / "linked-dir"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are not available on this platform")
    payload = ModelDownloadRequest(provider="huggingface", repo_id="org/demo", dir_name="linked-dir")
    with pytest.raises(model_service.ModelError) as captured:
        model_service.create_download_task(db_session, payload)
    assert captured.value.status_code == 409

    # Even a persisted/edited spec must not write through a symlink.
    task = _mk_task(
        db_session,
        kind="model_pull",
        spec={"provider": "huggingface", "repo_id": "org/demo", "dir_name": "linked-dir"},
        target_image=str(link),
    )
    result = await model_ops.run_model_pull(task, OperationContext(task.id))
    assert result["success"] is False
    assert not (outside / ".mirrorx.json").exists()


# ── image bundle boundaries ────────────────────────────────────────────────


def test_image_export_request_rejects_traversal_bundle_name():
    with pytest.raises(ValidationError):
        ImageExportRequest(source_image="docker.io/library/nginx:latest", bundle_name="../../escape")
    with pytest.raises(ValidationError):
        ImageExportRequest(source_image="docker.io/library/nginx:latest", bundle_name="/etc/passwd")


@pytest.mark.asyncio
async def test_image_bundle_handler_rejects_poisoned_bundle_name(db_session, artifact_root):
    _, store = artifact_root
    task = _mk_task(
        db_session,
        kind="image_bundle_export",
        spec={"source_image": "docker.io/library/nginx:latest", "bundle_name": "../../escape"},
    )
    result = await image_ops.run_image_bundle_export(task, OperationContext(task.id))
    assert result["success"] is False and "名称不合法" in result["error"]
    assert not (store.parent / "escape").exists()
    assert not (store.parent / "escape.tar").exists()


def test_delete_bundle_only_removes_paths_inside_managed_store(db_session, artifact_root):
    _, store = artifact_root
    outside = store.parent / "outside.txt"
    outside.write_text("keep me", encoding="utf-8")
    oci = store / "images" / "tampered" / "oci"
    (oci / "blobs" / "sha256").mkdir(parents=True, exist_ok=True)
    (oci / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}', encoding="utf-8")
    (oci / "blobs" / "sha256" / "abc").write_bytes(b"blob")
    exports = store / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    (exports / "tampered.tar").write_bytes(b"tar")
    sidecar = exports / "tampered.json"
    sidecar.write_text('{"schema":"mirrorx-image-bundle/v1","bundle_name":"tampered"}', encoding="utf-8")
    (store / "images" / "keep").mkdir(parents=True, exist_ok=True)
    (store / "images" / "keep" / "file.txt").write_text("keep", encoding="utf-8")
    from app.features.images import bundle_index
    bundle_index.write_entries(store, [{
        "id": 7,
        "bundle_name": "tampered",
        "source_ref": "docker.io/library/nginx:latest",
        "manifest_digest": "sha256:abc",
        "platforms": ["linux/amd64"],
        "size_bytes": 3,
        "blobs": 1,
        "state": "exported",
        "oci_path": str(store),          # poisoned: ignored; canonical path is used
        "export_path": str(outside),     # poisoned: never deleted
        "sidecar_path": "exports/tampered.json",
        "created_at": "2026-12-25T00:00:00+00:00",
        "finished_at": "2026-12-25T00:00:00+00:00",
    }])

    image_service.delete_bundle(db_session, 7)

    assert outside.exists(), "delete must not escape IMAGE_STORE_PATH"
    assert store.exists() and (store / "images" / "keep" / "file.txt").exists(), "delete must not remove the store root or siblings"
    assert not (store / "images" / "tampered").exists()
    assert not (exports / "tampered.tar").exists()
    assert not sidecar.exists()
    hidden = json.loads((store / ".mirrorx-image-bundles.json").read_text(encoding="utf-8"))
    assert hidden["items"] == []


# ── migration up/down + ORM parity ─────────────────────────────────────────

LEGACY_SQL = """
CREATE TABLE sync_tasks (
    id INTEGER NOT NULL PRIMARY KEY,
    source_image VARCHAR(500) NOT NULL,
    target_image VARCHAR(500) NOT NULL,
    schedule VARCHAR(100),
    task_type VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL,
    src_tls_verify BOOLEAN NOT NULL,
    dest_tls_verify BOOLEAN NOT NULL,
    last_run_time DATETIME,
    last_status VARCHAR(20),
    source_repo VARCHAR(500),
    target_repo VARCHAR(500),
    repo_scope VARCHAR(20),
    tag_filter VARCHAR(200),
    parent_id INTEGER,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE TABLE sync_logs (
    id INTEGER NOT NULL PRIMARY KEY,
    task_id INTEGER NOT NULL,
    started_at DATETIME NOT NULL,
    finished_at DATETIME,
    status VARCHAR(20) NOT NULL,
    output TEXT,
    error TEXT,
    FOREIGN KEY(task_id) REFERENCES sync_tasks (id)
);
"""


def test_artifact_migration_upgrades_from_c9f_and_downgrades_cleanly(tmp_path, monkeypatch):
    db_path = tmp_path / "migration.db"
    monkeypatch.setattr(settings, "DB_PATH", str(db_path))
    con = sqlite3.connect(db_path)
    con.executescript(LEGACY_SQL)
    now = datetime.now(timezone.utc).isoformat()
    con.execute(
        "INSERT INTO sync_tasks (source_image,target_image,schedule,task_type,status,src_tls_verify,dest_tls_verify,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        ("a/b:1", "c/d:1", "0 2 * * *", "repo", "active", 1, 1, now, now),
    )
    con.execute(
        "INSERT INTO sync_tasks (source_image,target_image,schedule,task_type,status,src_tls_verify,dest_tls_verify,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        ("a/b:2", "c/d:2", "", "once", "active", 1, 1, now, now),
    )
    con.commit()
    con.close()

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.stamp(cfg, "c9f4a2b1d7e8")
    command.upgrade(cfg, "head")

    con = sqlite3.connect(db_path)
    kinds = dict(con.execute("SELECT task_type, kind FROM sync_tasks").fetchall())
    assert kinds == {"repo": "image_repo_sync", "once": "image_sync"}
    def columns(table: str) -> set[str]:
        return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
    assert columns("sync_tasks") == {c.name for c in Base.metadata.tables["sync_tasks"].columns}
    for table in ("model_assets", "registry_images"):
        assert columns(table) == {c.name for c in Base.metadata.tables[table].columns}, table
    assert "image_bundles" not in {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    indexes = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"ix_sync_tasks_kind", "ix_model_assets_id", "ix_registry_images_id"} <= indexes
    assert not {"ix_image_bundles_id", "ix_image_bundles_state"} & indexes
    con.close()

    command.downgrade(cfg, "c9f4a2b1d7e8")
    con = sqlite3.connect(db_path)
    assert "kind" not in {row[1] for row in con.execute("PRAGMA table_info(sync_tasks)")}
    assert "spec_json" not in {row[1] for row in con.execute("PRAGMA table_info(sync_tasks)")}
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not {"model_assets", "image_bundles", "registry_images"} & tables
    assert "image_bundles" not in Base.metadata.tables
    assert con.execute("SELECT COUNT(*) FROM sync_tasks").fetchone()[0] == 2
    con.close()


# ── model download logging improvements (issue #12) ────────────────────────


def test_worker_progress_monitor_emits_newly_completed_files(tmp_path):
    from app.features.models.worker import ProgressMonitor

    model_dir = tmp_path / "monitor-model"
    model_dir.mkdir()
    (model_dir / ".mirrorx.json").write_text("{}", encoding="utf-8")
    (model_dir / "existing.bin").write_bytes(b"old")
    events: list[dict] = []
    monitor = ProgressMonitor(str(model_dir), 0, 0.25, events.append)
    (model_dir / "sub").mkdir()
    (model_dir / "sub" / "new.bin").write_bytes(b"1234567")
    (model_dir / "model.safetensors.incomplete").write_bytes(b"partial")
    (model_dir / "sub" / "other.part").write_bytes(b"partial")
    (model_dir / "copy.tmp").write_bytes(b"tmp")
    monitor.sample()
    file_events = [event for event in events if event.get("type") == "file_done"]
    assert file_events == [{"type": "file_done", "path": "sub/new.bin", "bytes": 7}]
    monitor.sample()
    assert len([event for event in events if event.get("type") == "file_done"]) == 1
    (model_dir / "final.bin").write_bytes(b"ab")
    monitor.finish()
    assert [event["path"] for event in events if event.get("type") == "file_done"] == [
        "sub/new.bin",
        "final.bin",
    ]
    warnings = [event for event in events if event.get("type") == "warning"]
    assert len(warnings) == 1 and "临时文件残留" in warnings[0]["message"]


@pytest.mark.asyncio
async def test_model_pull_logs_time_heartbeat_and_file_completions(db_session, artifact_root, monkeypatch):
    import types

    model_root, _ = artifact_root
    task = _mk_task(
        db_session,
        kind="model_pull",
        spec={"provider": "huggingface", "repo_id": "org/demo", "revision": "main", "dir_name": "Log-Demo"},
        target_image=str(model_root / "Log-Demo"),
    )
    events = [
        {"type": "stage", "stage": "metadata"},
        {"type": "meta", "bytes_total": 1000, "files_total": 2},
        {"type": "progress", "bytes_downloaded": 10, "bytes_total": 1000},
        {"type": "progress", "bytes_downloaded": 15, "bytes_total": 1000},
        {"type": "progress", "bytes_downloaded": 300, "bytes_total": 1000},
        {"type": "file_done", "path": "weights/a.bin", "bytes": 500},
        {"type": "warning", "message": "下载目录中发现 1 个未完成的临时文件残留"},
        {"type": "done", "bytes_downloaded": 1000, "bytes_total": 1000, "files_total": 2},
    ]
    ticks = iter([0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0])

    async def fake_exec(*cmd, **kwargs):
        return FakeProc(events)

    monkeypatch.setattr(model_ops.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(model_ops, "MODEL_PROGRESS_LOG_INTERVAL_SECONDS", 2.0)
    monkeypatch.setattr(model_ops, "time", types.SimpleNamespace(monotonic=lambda: next(ticks)))
    monkeypatch.setattr(model_ops._integrity, "bind_model", lambda *a, **k: {"file_count": 2})
    monkeypatch.setattr(model_ops.model_service, "refresh_one", lambda db, name: None)
    ctx = OperationContext(task.id)
    result = await model_ops.run_model_pull(task, ctx)
    assert result["success"] is True
    text = "\n".join(ctx.lines)
    assert "开始下载 2 个文件，共 1000 字节" in text
    # Same 1% repeated later: only the time-based heartbeat logs it once.
    assert text.count("下载进度 1% · 15/1000 字节") == 1
    assert "下载进度 30% · 300/1000 字节" in text
    assert "文件完成：weights/a.bin（500 字节，耗时 4.0s）" in text
    assert "警告：下载目录中发现 1 个未完成的临时文件残留" in text
    assert (Path(settings.STATE_DIR) / "logs" / f"model-{task.id}.log").is_file()
    tokens.pop(task.id)


def test_task_worker_log_endpoint_downloads_only_state_logs(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "STATE_DIR", str(tmp_path / "worker-state"))
    task = _mk_task(db_session, kind="model_pull")
    log_dir = tmp_path / "worker-state" / "logs"
    log_dir.mkdir(parents=True)
    log_file = log_dir / f"model-{task.id}.log"
    log_file.write_bytes(b"SDK stderr line\nsecond line\n")
    response = client.get(f"/api/tasks/{task.id}/logs/file")
    assert response.status_code == 200
    assert response.text == "SDK stderr line\nsecond line\n"
    assert response.headers["content-type"].startswith("text/plain")
    assert f"mirrorx-task-{task.id}-worker.log" in response.headers["content-disposition"]
    other = _mk_task(db_session, kind="model_pull")
    assert client.get(f"/api/tasks/{other.id}/logs/file").status_code == 404
    assert client.get("/api/tasks/999999/logs/file").status_code == 404
