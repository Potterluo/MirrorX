from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from app.config import settings
from app.features.images import bundle_operations as image_ops
from app.features.images import bundle_service as image_service
from app.features.images.bundle_schemas import ImageExportRequest
from app.features.models import operations as model_ops
from app.features.models import service as model_service
from app.features.models import tokens
from app.features.models.integrity import MANIFEST_NAME, read_manifest
from app.features.models.orm import ModelAsset, RegistryImage
from app.features.models.schemas import ModelBindRequest, ModelVerifyRequest
from app.features.tasks.models import SyncTask
from app.execution import OperationContext


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_sha(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def make_model(root: Path, name: str = "Demo-Model") -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "config.json").write_text(json.dumps({"architectures": ["Qwen3ForCausalLM"], "model_type": "qwen3", "max_position_embeddings": 32768}), encoding="utf-8")
    (directory / "model.safetensors").write_bytes(b"weights")
    (directory / "README.md").write_text("# Demo\n", encoding="utf-8")
    (directory / ".mirrorx.json").write_text('{"managed_by":"MirrorX"}', encoding="utf-8")
    return directory


def upstream_for(directory: Path, *, commit: str = "commit-one") -> dict:
    files = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(directory).as_posix()
        if rel.startswith("."):
            continue
        data = path.read_bytes()
        if rel.endswith((".json", ".md")):
            files.append({"path": rel, "size": len(data), "algorithm": "git-sha1", "hash": git_sha(data)})
        else:
            files.append({"path": rel, "size": len(data), "algorithm": "sha256", "hash": sha(data)})
    return {"provider": "huggingface", "repo_id": "org/demo", "revision": "main", "commit": commit, "endpoint": "https://upstream.test", "files": files, "allow_patterns": [], "ignore_patterns": []}


@pytest.fixture
def model_root(tmp_path, monkeypatch):
    root = tmp_path / "model"
    root.mkdir()
    monkeypatch.setattr(settings, "MODEL_ROOT", str(root))
    monkeypatch.setattr(settings, "IMAGE_STORE_PATH", str(tmp_path / "image-store"))
    return root


def test_catalog_refresh_and_list_excludes_hidden_files(db_session, model_root):
    directory = make_model(model_root, "Qwen3-Demo")
    (directory / ".mirrorx-integrity.json").write_text("{}", encoding="utf-8")
    info = model_service.refresh_models(db_session)
    assert info["available"] is True and info["count"] == 1
    row = db_session.query(ModelAsset).one()
    assert row.file_count == 3 and row.kind == "model" and row.family == "Qwen"
    page = model_service.list_models(db_session)
    assert page["total"] == 1 and page["stats"]["models"] == 1
    assert page["items"][0]["id"] == "public:Qwen3-Demo"
    assert page["items"][0]["status"] == "unbound"
    detail = model_service.get_model_detail(db_session, "public:Qwen3-Demo")
    assert detail and {f["path"] for f in detail["files"]} == {"config.json", "model.safetensors", "README.md"}
    assert detail["metadata"]["architecture"] == "Qwen3ForCausalLM"


def test_bind_and_async_verify_detects_change_without_storing_token(db_session, model_root, monkeypatch):
    directory = make_model(model_root)
    model_service.refresh_models(db_session)
    upstream = upstream_for(directory)
    monkeypatch.setattr(model_service._integrity, "fetch_upstream", lambda *a, **k: upstream)
    monkeypatch.setattr(model_ops._integrity, "fetch_upstream", lambda *a, **k: upstream)

    status = model_service.bind_model(
        db_session,
        "public:Demo-Model",
        ModelBindRequest(provider="huggingface", repo_id="org/demo", revision="main", token="bind-secret"),
    )
    assert status["bound"] is True
    manifest_text = (directory / MANIFEST_NAME).read_text(encoding="utf-8")
    assert "bind-secret" not in manifest_text
    assert read_manifest(directory)["schema"] == "mirrorx-integrity/v1"

    task = model_service.create_verify_task(db_session, "public:Demo-Model", ModelVerifyRequest(token="verify-secret"))
    assert task.kind == "model_verify" and task.last_status == "queued"
    assert "verify-secret" not in (task.spec_json or "")
    assert tokens.get(task.id) == "verify-secret"

    ctx = OperationContext(task.id)
    result = asyncio.run(model_ops.run_model_verify(task, ctx))
    assert result["success"] is True and result["result"]["status"] == "consistent"
    saved = read_manifest(directory)
    assert saved["last_check"]["status"] == "consistent"
    assert saved["last_check"]["counts"]["verified"] == 3
    assert "verify-secret" not in json.dumps(result, ensure_ascii=False)
    task.last_status = "success"
    db_session.commit()

    # same-size content change is reported as a hash mismatch
    original = (directory / "config.json").read_bytes()
    (directory / "config.json").write_bytes(b"X" + original[1:])
    second = model_service.create_verify_task(db_session, "public:Demo-Model", ModelVerifyRequest())
    result2 = asyncio.run(model_ops.run_model_verify(second, OperationContext(second.id)))
    assert result2["success"] is True and result2["result"]["status"] == "mismatch"
    saved2 = read_manifest(directory)
    assert saved2["last_check"]["counts"]["modified"] == 1
    assert saved2["last_check"]["issues"][0]["path"] == "config.json"


def test_integrity_api_list_bind_and_verify_task(client, model_root, monkeypatch):
    directory = make_model(model_root, "Api-Model")
    upstream = upstream_for(directory)
    monkeypatch.setattr(model_service._integrity, "fetch_upstream", lambda *a, **k: upstream)

    refresh = client.post("/api/models/refresh")
    assert refresh.status_code == 200 and refresh.json()["count"] == 1
    listing = client.get("/api/models", params={"status": "unbound"})
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1 and body["items"][0]["id"] == "public:Api-Model"
    model_id = body["items"][0]["id"]

    bound = client.post(
        f"/api/models/{model_id}/integrity/bind",
        json={"provider": "huggingface", "repo_id": "org/demo", "token": "api-secret"},
    )
    assert bound.status_code == 200 and bound.json()["bound"] is True
    assert "api-secret" not in bound.text
    assert "api-secret" not in (directory / MANIFEST_NAME).read_text(encoding="utf-8")

    task = client.post(f"/api/models/{model_id}/integrity/verify", json={})
    assert task.status_code == 202
    payload = task.json()
    assert payload["kind"] == "model_verify"
    assert "detail" not in payload
    # The task list exposes the new kind and progress fields while old fields stay.
    tasks = client.get("/api/tasks", params={"kind": "model_verify"}).json()
    assert any(item["id"] == payload["id"] for item in tasks["items"])


def test_model_download_is_queued_and_rejects_unmanaged_target(client, model_root):
    (model_root / "existing-unmanaged").mkdir()
    rejected = client.post("/api/models/download", json={"provider": "huggingface", "repo_id": "org/demo", "dir_name": "existing-unmanaged"})
    assert rejected.status_code == 409
    created = client.post(
        "/api/models/download",
        json={"provider": "huggingface", "repo_id": "org/new-model", "revision": "main", "dir_name": "new-model", "token": "download-secret"},
    )
    assert created.status_code == 201
    data = created.json()
    assert data["kind"] == "model_pull" and data["last_status"] == "queued"
    task = client.get(f"/api/tasks/{data['id']}").json()
    assert task["source_image"] == "org/new-model"
    assert "download-secret" not in json.dumps(task)


def test_discovery_routes_use_cached_service_and_surface_errors(client, monkeypatch):
    monkeypatch.setattr(model_service._discovery, "leaderboard", lambda **kwargs: {"provider": kwargs["provider"], "items": [{"id": "org/demo"}], "cached": True})
    monkeypatch.setattr(model_service._discovery, "search", lambda **kwargs: {"query": kwargs["query"], "items": [], "errors": [], "sources": []})
    lb = client.get("/api/models/discovery/leaderboard", params={"provider": "huggingface"})
    assert lb.status_code == 200 and lb.json()["items"][0]["id"] == "org/demo"
    search = client.get("/api/models/discovery/search", params={"q": "qwen", "provider": "all"})
    assert search.status_code == 200 and search.json()["query"] == "qwen"
    bad = client.get("/api/models/discovery/leaderboard", params={"provider": "other"})
    assert bad.status_code == 422


class FakeCtx:
    def __init__(self, db_factory):
        self.db_factory = db_factory
        self.events: list[str] = []

    def session(self):
        return self.db_factory()

    def emit(self, line):
        self.events.append(str(line))

    def update_task(self, **kwargs):
        return None


def test_offline_image_bundle_export_writes_oci_tar_sidecar(db_session, model_root, monkeypatch):
    # The Registry browser only lists configured hosts and catalog-discovered rows.
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", "quay.io,harbor.local")
    db_session.add(SyncTask(source_image="quay.io/ascend/vllm-ascend:v0.9.2", target_image="harbor.local/ascend/vllm-ascend:v0.9.2", schedule="", task_type="once", status="active", last_status="success"))
    db_session.add(RegistryImage(registry="quay.io", repository="ascend/vllm-ascend", tag="v0.9.2", source="catalog"))
    db_session.commit()
    registries = image_service.list_registries(db_session)
    assert [item["id"] for item in registries["items"]] == ["harbor.local", "quay.io"]
    images = image_service.list_registry_images(db_session, registry="quay.io")
    assert images["total"] == 1 and images["items"][0]["repository"] == "ascend/vllm-ascend"

    created = image_service.create_export_task(db_session, ImageExportRequest(source_image="quay.io/ascend/vllm-ascend:v0.9.2"))
    task_id = created["task"]["id"]
    bundle_name = created["bundle_name"]
    task = db_session.get(SyncTask, task_id)

    async def fake_copy(ctx, source, oci_dir, tls_verify):
        (oci_dir / "blobs" / "sha256").mkdir(parents=True)
        (oci_dir / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}', encoding="utf-8")
        (oci_dir / "blobs" / "sha256" / "abc").write_bytes(b"blob-content")

    raw = json.dumps({"manifests": [{"platform": {"os": "linux", "architecture": "amd64"}}, {"platform": {"os": "linux", "architecture": "arm64"}}]}).encode()

    async def fake_inspect(ctx, oci_dir):
        return raw

    monkeypatch.setattr(image_ops, "_run_skopeo_copy", fake_copy)
    monkeypatch.setattr(image_ops, "_run_skopeo_inspect", fake_inspect)
    from app import execution as app_execution
    result = asyncio.run(image_ops.run_image_bundle_export(task, FakeCtx(app_execution.SessionLocal)))
    assert result["success"] is True
    assert result["result"]["manifest_digest"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert result["result"]["platforms"] == ["linux/amd64", "linux/arm64"]
    listing = image_service.list_bundles(db_session)
    assert listing["total"] == 1 and listing["items"][0]["state"] == "exported"
    bundle = listing["items"][0]
    assert bundle["bundle_name"] == bundle_name
    assert Path(bundle["export_path"]).is_file() and Path(bundle["sidecar_path"]).is_file()
    sidecar = json.loads(Path(bundle["sidecar_path"]).read_text(encoding="utf-8"))
    assert sidecar["schema"] == "mirrorx-image-bundle/v1" and sidecar["tar_sha256"].startswith("sha256:")
    index_data = json.loads((Path(image_service.store_root()) / ".mirrorx-image-bundles.json").read_text(encoding="utf-8"))
    assert index_data["schema"] == "mirrorx-image-bundles/v1"
    assert index_data["items"][0]["bundle_name"] == bundle_name


def test_offline_bundle_export_failure_marks_bundle_failed(db_session, model_root, monkeypatch):
    created = image_service.create_export_task(db_session, ImageExportRequest(source_image="docker.io/library/nginx:latest"))
    task = db_session.get(SyncTask, created["task"]["id"])

    async def fake_copy(ctx, source, oci_dir, tls_verify):
        raise RuntimeError("registry unreachable")

    async def fake_inspect(ctx, oci_dir):
        return b"{}"

    monkeypatch.setattr(image_ops, "_run_skopeo_copy", fake_copy)
    monkeypatch.setattr(image_ops, "_run_skopeo_inspect", fake_inspect)
    from app import execution as app_execution
    result = asyncio.run(image_ops.run_image_bundle_export(task, FakeCtx(app_execution.SessionLocal)))
    assert result["success"] is False and "registry unreachable" in result["error"]
    assert image_service.list_bundles(db_session)["total"] == 0
