"""Task observability tests: running-log mirroring and bundle-export progress.

These tests drive the real ``execute_operation`` dispatcher with in-memory
mocks for skopeo (never network / never a real registry).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from app import execution
from app.config import settings
from app.execution import OperationContext
from app.features.images import bundle_operations as image_ops
from app.features.images import bundle_service as image_service
from app.features.images.bundle_schemas import ImageExportRequest
from app.models import SyncLog, SyncTask


@pytest.fixture
def bundle_store(tmp_path, monkeypatch):
    store = tmp_path / "image-store"
    store.mkdir()
    monkeypatch.setattr(settings, "IMAGE_STORE_PATH", str(store))
    return store


def _mk_task(
    db,
    *,
    kind: str = "model_pull",
    last_status: str = "queued",
    spec: dict | None = None,
) -> SyncTask:
    task = SyncTask(
        source_image="org/demo",
        target_image="/mnt/model/demo",
        schedule="",
        task_type="once",
        status="active",
        last_status=last_status,
        src_tls_verify=True,
        dest_tls_verify=True,
        kind=kind,
        spec_json=json.dumps(spec or {}, ensure_ascii=False),
        phase="queued",
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _snapshot(task_id: int) -> dict:
    """Read the task + newest log through a fresh session (like GET /logs)."""
    db = execution.SessionLocal()
    try:
        task = db.get(SyncTask, task_id)
        log = (
            db.query(SyncLog)
            .filter(SyncLog.task_id == task_id)
            .order_by(SyncLog.id.desc())
            .first()
        )
        return {
            "phase": task.phase,
            "last_status": task.last_status,
            "progress_current": task.progress_current,
            "progress_total": task.progress_total,
            "progress_unit": task.progress_unit,
            "result": task.result,
            "log_status": log.status if log else None,
            "log_output": (log.output or "") if log else None,
            "log_error": (log.error or "") if log else None,
        }
    finally:
        db.close()


# ── Running log persistence ────────────────────────────────────────


def test_operation_context_emit_mirrors_lines_to_running_log(db_session):
    task = _mk_task(db_session, last_status="running")
    log = SyncLog(task_id=task.id, status="running", output="")
    db_session.add(log)
    db_session.commit()

    ctx = OperationContext(task.id)
    ctx.emit("[mirrorx] 开始任务 #1")
    ctx.emit("[mirrorx] 拉取镜像到本地 OCI 镜像仓：org/demo")
    ctx.emit("")
    ctx.emit("   ")
    ctx.emit("最后一行")

    # lines are available immediately, blank lines are ignored
    assert ctx.lines == [
        "[mirrorx] 开始任务 #1",
        "[mirrorx] 拉取镜像到本地 OCI 镜像仓：org/demo",
        "最后一行",
    ]
    db_session.expire_all()
    row = db_session.query(SyncLog).filter(SyncLog.task_id == task.id).one()
    assert row.status == "running"
    assert row.finished_at is None
    assert row.output == "\n".join(ctx.lines)
    db_session.expire_all()
    assert db_session.get(SyncTask, task.id).last_status == "running"


def test_operation_context_emit_survives_log_persistence_failure(db_session):
    task = _mk_task(db_session, last_status="running")

    class BrokenSessionFactory:
        def __call__(self):
            raise RuntimeError("database is locked")

    ctx = OperationContext(task.id)
    ctx.SessionLocal = BrokenSessionFactory()

    # A failed progress mirror must never break the operation itself.
    ctx.emit("line while the database is unavailable")
    ctx.emit("second line")

    assert ctx.lines == ["line while the database is unavailable", "second line"]


def test_operation_context_emit_tracks_tail_limit_like_final_output(db_session):
    task = _mk_task(db_session, last_status="running")
    log = SyncLog(task_id=task.id, status="running", output="")
    db_session.add(log)
    db_session.commit()

    ctx = OperationContext(task.id)
    for index in range(5):
        ctx.emit(f"line-{index}")

    db_session.expire_all()
    row = db_session.query(SyncLog).filter(SyncLog.task_id == task.id).one()
    assert row.output == "\n".join(f"line-{index}" for index in range(5))
    assert row.output == ctx._render_output(ctx.lines)


@pytest.mark.asyncio
async def test_execute_operation_exposes_live_logs_through_logs_api_before_completion(
    client, db_session, monkeypatch
):
    task = _mk_task(db_session, last_status="queued")
    started = asyncio.Event()
    release = asyncio.Event()

    async def fake_dispatch(task_obj, ctx):
        started.set()
        ctx.emit("live line one")
        await release.wait()
        ctx.emit("live line two")
        return {"success": True, "result": {"ok": True}}

    monkeypatch.setattr(execution, "_dispatch_operation", fake_dispatch)
    runner = asyncio.create_task(execution.execute_operation(task.id))
    await asyncio.wait_for(started.wait(), timeout=2)

    # While the handler is still awaiting, GET /logs already shows the start
    # line, the start-of-task line and the first live line.
    response = client.get(f"/api/tasks/{task.id}/logs")
    assert response.status_code == 200
    logs = response.json()
    assert len(logs) == 1
    assert logs[0]["status"] == "running"
    output = logs[0]["output"]
    assert "开始任务" in output and "live line one" in output
    assert "live line two" not in output

    release.set()
    await asyncio.wait_for(runner, timeout=3)

    logs = client.get(f"/api/tasks/{task.id}/logs").json()
    assert logs[0]["status"] == "success"
    assert "live line one" in logs[0]["output"]
    assert "live line two" in logs[0]["output"]
    task_body = client.get(f"/api/tasks/{task.id}").json()
    assert task_body["last_status"] == "success" and task_body["phase"] == "completed"


# ── Offline image bundle export ────────────────────────────────────


@pytest.mark.asyncio
async def test_bundle_export_reports_stage_progress_and_logs_through_execution(
    client, db_session, bundle_store, monkeypatch
):
    created = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="docker.registry.test/team/app:v1", platform="linux/amd64"),
    )
    task_id = created["task"]["id"]
    snapshots: list[tuple[str, dict]] = []
    copy_platforms: list[str | None] = []

    async def fake_copy(ctx, source, oci_dir, tls_verify, platform=None):
        copy_platforms.append(platform)
        snapshots.append(("copy-start", _snapshot(task_id)))
        ctx.emit("[mirrorx] fake skopeo: Copying blob sha256:abc")
        (oci_dir / "blobs" / "sha256").mkdir(parents=True)
        (oci_dir / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}', encoding="utf-8")
        (oci_dir / "blobs" / "sha256" / "abc").write_bytes(b"blob-content")
        snapshots.append(("copy-end", _snapshot(task_id)))

    raw = json.dumps(
        {"manifests": [{"platform": {"os": "linux", "architecture": "amd64"}}]}
    ).encode()

    async def fake_inspect(ctx, oci_dir):
        snapshots.append(("inspect", _snapshot(task_id)))
        return raw

    real_make_tar = image_ops._make_tar

    def spy_make_tar(oci_dir: Path, export_path: Path) -> None:
        snapshots.append(("tar", _snapshot(task_id)))
        real_make_tar(oci_dir, export_path)

    real_sha256 = image_ops._sha256_file

    def spy_sha256(path: Path) -> str:
        snapshots.append(("sha256", _snapshot(task_id)))
        return real_sha256(path)

    monkeypatch.setattr(image_ops, "_run_skopeo_copy", fake_copy)
    monkeypatch.setattr(image_ops, "_run_skopeo_inspect", fake_inspect)
    monkeypatch.setattr(image_ops, "_make_tar", spy_make_tar)
    monkeypatch.setattr(image_ops, "_sha256_file", spy_sha256)

    await execution.execute_operation(task_id)

    by_stage = dict(snapshots)
    assert copy_platforms == ["linux/amd64"]

    # pulling starts at 0/4 and the start + pull lines are already persisted.
    copy_start = by_stage["copy-start"]
    assert copy_start["phase"] == "pulling" and copy_start["last_status"] == "running"
    assert copy_start["progress_current"] == 0
    assert copy_start["progress_total"] == 4
    assert copy_start["progress_unit"] == "stages"
    assert "开始任务" in copy_start["log_output"]
    assert "拉取镜像到本地 OCI 镜像仓" in copy_start["log_output"]
    assert "开始拉取镜像" in copy_start["log_output"]
    assert "docker.registry.test/team/app:v1" in copy_start["log_output"]

    # skopeo output is mirrored into the running log while the copy runs.
    assert "fake skopeo: Copying blob sha256:abc" in by_stage["copy-end"]["log_output"]
    assert "镜像拉取完成" not in by_stage["copy-end"]["log_output"]

    # copy done -> 1/4; inspecting starts at 1/4.
    inspect = by_stage["inspect"]
    assert inspect["phase"] == "inspecting" and inspect["last_status"] == "running"
    assert inspect["progress_current"] == 1 and inspect["progress_total"] == 4
    assert "镜像拉取完成" in inspect["log_output"]

    # inspect done -> 2/4; packaging starts at 2/4 with digest/platform log.
    tar = by_stage["tar"]
    assert tar["phase"] == "packaging" and tar["progress_current"] == 2
    assert "开始打包离线镜像 tar" in tar["log_output"]
    assert "镜像清单检查完成" in tar["log_output"]
    assert "digest=sha256:" in tar["log_output"]
    assert "linux/amd64" in tar["log_output"]

    # tar done -> 3/4 before sha256/sidecar.
    sha = by_stage["sha256"]
    assert sha["phase"] == "packaging" and sha["progress_current"] == 3
    assert "离线镜像 tar 打包完成" in sha["log_output"]

    final = _snapshot(task_id)
    assert final["last_status"] == "success" and final["phase"] == "completed"
    assert final["progress_current"] == 4
    assert final["progress_total"] == 4 and final["progress_unit"] == "stages"
    output = final["log_output"]
    for needle in (
        "开始任务",
        "拉取镜像到本地 OCI 镜像仓",
        "镜像拉取完成",
        "镜像清单检查完成",
        "开始打包离线镜像 tar",
        "离线镜像 tar 打包完成",
        "tar sha256 计算完成",
        "sidecar 已写入",
        "离线镜像包导出完成",
    ):
        assert needle in output, needle
    expected_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    assert expected_digest in output
    assert final["log_status"] == "success" and final["log_error"] == ""

    # Bundle/sidecar remain intact, and sidecar timestamps are timezone-aware.
    listing = image_service.list_bundles(db_session)
    bundle = next(item for item in listing["items"] if item["bundle_name"] == created["bundle_name"])
    assert bundle["state"] == "exported"
    sidecar = json.loads(Path(bundle["sidecar_path"]).read_text(encoding="utf-8"))
    assert sidecar["created_at"].endswith("+00:00")
    assert sidecar["platforms"] == ["linux/amd64"]
    assert sidecar["tar_sha256"] == final["result"]["tar_sha256"]
    assert Path(bundle["export_path"]).is_file()

    # The task API returns the final stage progress, result and log output.
    api_task = client.get(f"/api/tasks/{task_id}").json()
    assert api_task["last_status"] == "success" and api_task["phase"] == "completed"
    assert api_task["progress_current"] == 4 and api_task["progress_total"] == 4
    assert api_task["progress_unit"] == "stages"
    assert api_task["result"]["bundle_name"] == created["bundle_name"]
    api_logs = client.get(f"/api/tasks/{task_id}/logs").json()
    assert api_logs[0]["status"] == "success"
    assert "离线镜像包导出完成" in api_logs[0]["output"]


@pytest.mark.asyncio
async def test_bundle_export_failure_keeps_stage_progress_and_writes_failure_log(
    db_session, bundle_store, monkeypatch
):
    # No platform -> the legacy four-argument _run_skopeo_copy signature.
    created = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="docker.registry.test/team/app:v1"),
    )
    task_id = created["task"]["id"]
    snapshots: list[dict] = []

    async def fake_copy(ctx, source, oci_dir, tls_verify):
        ctx.emit("[mirrorx] fake skopeo: retrying blob")
        snapshots.append(_snapshot(task_id))
        raise RuntimeError("registry unreachable")

    monkeypatch.setattr(image_ops, "_run_skopeo_copy", fake_copy)

    await execution.execute_operation(task_id)

    # While copying, progress is already 0/4 stages and the pull log exists.
    assert snapshots[0]["phase"] == "pulling"
    assert snapshots[0]["progress_current"] == 0
    assert snapshots[0]["progress_total"] == 4
    assert snapshots[0]["progress_unit"] == "stages"
    assert "开始拉取镜像" in snapshots[0]["log_output"]
    assert "fake skopeo: retrying blob" in snapshots[0]["log_output"]

    final = _snapshot(task_id)
    assert final["last_status"] == "failed" and final["phase"] == "failed"
    assert final["progress_current"] == 0
    assert final["progress_total"] == 4 and final["progress_unit"] == "stages"
    assert final["log_status"] == "failed"
    assert "fake skopeo: retrying blob" in final["log_output"]
    assert "离线镜像包导出失败：registry unreachable" in final["log_output"]
    assert final["result"]["success"] is False
    assert "registry unreachable" in final["result"]["error"]

    assert all(item["bundle_name"] != created["bundle_name"] for item in image_service.list_bundles(db_session)["items"])
    assert not (Path(image_service.store_root()) / "images" / created["bundle_name"]).exists()


@pytest.mark.asyncio
async def test_bundle_export_cancel_during_pull_cancels_copy_and_heartbeat(
    client, db_session, bundle_store, monkeypatch
):
    created = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="docker.registry.test/team/app:v1", platform="linux/amd64"),
    )
    task_id = created["task"]["id"]
    copy_started = asyncio.Event()
    copy_cancelled = asyncio.Event()

    async def fake_copy(ctx, source, oci_dir, tls_verify, platform=None):
        copy_started.set()
        ctx.emit("[mirrorx] fake skopeo: Copying blob sha256:slow")
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            copy_cancelled.set()
            raise

    monkeypatch.setattr(image_ops, "_run_skopeo_copy", fake_copy)
    monkeypatch.setattr(image_ops, "PULL_HEARTBEAT_SECONDS", 0.02)

    runner = asyncio.create_task(execution.execute_operation(task_id))
    await asyncio.wait_for(copy_started.wait(), timeout=2)

    # The heartbeat is written for long pulls and also refreshes the running log.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 2
    output = ""
    while loop.time() < deadline:
        output = _snapshot(task_id)["log_output"] or ""
        if "仍在拉取镜像" in output:
            break
        await asyncio.sleep(0.02)
    assert "仍在拉取镜像" in output and "已耗时" in output

    assert await execution.cancel_sync(task_id, timeout=3) is True
    try:
        await runner
    except asyncio.CancelledError:
        pass
    assert copy_cancelled.is_set()

    final = _snapshot(task_id)
    assert final["last_status"] == "cancelled" and final["phase"] == "cancelled"
    assert final["result"]["success"] is False and final["result"]["cancelled"] is True
    assert final["result"]["error"] == "Task cancelled by user"
    assert final["progress_current"] == 0
    assert final["progress_total"] == 4 and final["progress_unit"] == "stages"
    assert final["log_status"] == "cancelled"
    assert final["log_output"].count("离线镜像包导出已取消") == 1
    for needle in (
        "拉取镜像到本地 OCI 镜像仓",
        "fake skopeo: Copying blob sha256:slow",
        "仍在拉取镜像",
        "离线镜像包导出已取消",
    ):
        assert needle in final["log_output"], needle

    # Heartbeat was cancelled and awaited: no lines arrive after cancellation.
    lines_after_cancel = final["log_output"]
    await asyncio.sleep(0.1)
    assert _snapshot(task_id)["log_output"] == lines_after_cancel

    assert all(item["bundle_name"] != created["bundle_name"] for item in image_service.list_bundles(db_session)["items"])
    assert not (Path(image_service.store_root()) / "images" / created["bundle_name"]).exists()

    api_task = client.get(f"/api/tasks/{task_id}").json()
    assert api_task["last_status"] == "cancelled" and api_task["phase"] == "cancelled"
    assert api_task["progress_total"] == 4 and api_task["progress_unit"] == "stages"


@pytest.mark.asyncio
async def test_operation_crash_marks_phase_failed_and_keeps_running_log(db_session, monkeypatch):
    task = _mk_task(db_session, last_status="queued")

    async def fake_dispatch(task_obj, ctx):
        ctx.emit("before crash")
        raise RuntimeError("handler crashed")

    monkeypatch.setattr(execution, "_dispatch_operation", fake_dispatch)

    await execution.execute_operation(task.id)

    final = _snapshot(task.id)
    assert final["last_status"] == "failed" and final["phase"] == "failed"
    assert final["log_status"] == "failed"
    assert "handler crashed" in final["log_error"]
    assert final["result"] == {"success": False, "error": "handler crashed"}
    assert "开始任务" in final["log_output"]
    assert "before crash" in final["log_output"]
