"""Tests for multi-architecture offline image bundle export and probing."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from app.config import settings
from app.execution import OperationContext
from app.features.images import bundle_controller, bundle_operations as image_ops
from app.features.images import bundle_service as image_service
from app.features.images.bundle_schemas import ImageExportRequest
from app.models import SyncTask


@pytest.fixture
def bundle_env(tmp_path, monkeypatch):
    store = tmp_path / "image-store"
    store.mkdir()
    monkeypatch.setattr(settings, "IMAGE_STORE_PATH", str(store))
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "bundle-platforms.db"))
    return store


def _new_task(db, *, spec: dict, source_image: str = "docker.io/library/nginx:latest"):
    task = SyncTask(
        source_image=source_image,
        target_image="demo.tar",
        schedule="",
        task_type="once",
        status="active",
        last_status="queued",
        src_tls_verify=True,
        dest_tls_verify=True,
        kind="image_bundle_export",
        spec_json=json.dumps(spec, ensure_ascii=False),
        phase="queued",
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@pytest.mark.parametrize("value", ["linux/amd64", "linux/arm64", "linux/arm/v7", "windows/amd64", "linux/arm64/v8"])
def test_image_export_request_accepts_valid_platform(value):
    request = ImageExportRequest(source_image="docker.io/library/nginx:latest", platform=value)
    assert request.platform == value


@pytest.mark.parametrize(
    "value",
    [
        "../amd64",
        "linux/../amd64",
        "linux/amd64; rm -rf /",
        "linux/amd64 --debug",
        "linux/amd64 && id",
        "linux\\amd64",
        "linux/amd64/",
        "/linux/amd64",
        "linux/amd64/v1/x",
        "linux/amd64\nid",
        "linux",
        "linux/amd64 x",
        "linux/amd64|cat",
    ],
)
def test_image_export_request_rejects_invalid_platform(value):
    with pytest.raises(ValueError):
        ImageExportRequest(source_image="docker.io/library/nginx:latest", platform=value)


def test_image_export_request_empty_platform_means_all():
    assert ImageExportRequest(source_image="docker.io/library/nginx:latest", platform=None).platform is None
    assert ImageExportRequest(source_image="docker.io/library/nginx:latest", platform="  ").platform is None


def test_create_export_task_persists_platform_and_keeps_response_shape(db_session, bundle_env):
    created = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="docker.io/library/nginx:latest", platform="linux/arm/v7"),
    )
    assert set(created) == {"task", "bundle_name"}
    task = db_session.get(SyncTask, created["task"]["id"])
    assert task.kind == "image_bundle_export"
    assert task.spec["platform"] == "linux/arm/v7"
    assert created["task"]["kind"] == "image_bundle_export"

    default_created = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="docker.io/library/nginx:latest"),
    )
    default_task = db_session.get(SyncTask, default_created["task"]["id"])
    assert default_task.spec["platform"] is None
    assert default_created["bundle_name"] != created["bundle_name"]


def test_create_export_task_revalidates_platform_at_service_boundary(db_session, bundle_env):
    tampered = ImageExportRequest.model_construct(
        source_image="docker.io/library/nginx:latest",
        bundle_name=None,
        tls_verify=True,
        platform="../escape",
    )
    with pytest.raises(image_service.ImageError) as captured:
        image_service.create_export_task(db_session, tampered)
    assert captured.value.status_code == 422
    assert db_session.query(SyncTask).count() == 0


@pytest.mark.asyncio
async def test_run_skopeo_copy_all_when_platform_is_empty(monkeypatch):
    captured: list[list[str]] = []

    async def fake_stream(cmd, ctx, *, capture_stdout=False):
        captured.append(list(cmd))
        return 0, b"", ""

    monkeypatch.setattr(image_ops, "_stream_process", fake_stream)
    await image_ops._run_skopeo_copy(object(), "docker.io/library/nginx:latest", Path("oci-dir"), True)
    cmd = captured[0]
    assert "--all" in cmd
    assert not any(part.startswith("--override-") for part in cmd)
    assert cmd[-2:] == ["docker://docker.io/library/nginx:latest", f"oci:{Path('oci-dir')}"]


@pytest.mark.asyncio
async def test_run_skopeo_copy_uses_override_flags_for_platform(monkeypatch):
    captured: list[list[str]] = []

    async def fake_stream(cmd, ctx, *, capture_stdout=False):
        captured.append(list(cmd))
        return 0, b"", ""

    monkeypatch.setattr(image_ops, "_stream_process", fake_stream)
    await image_ops._run_skopeo_copy(
        object(), "docker.io/library/nginx:latest", Path("oci-dir"), False, platform="linux/arm/v7"
    )
    cmd = captured[0]
    assert "--all" not in cmd
    assert "--override-os=linux" in cmd
    assert "--override-arch=arm" in cmd
    assert "--override-variant=v7" in cmd
    assert "--src-tls-verify=false" in cmd
    assert cmd[-2:] == ["docker://docker.io/library/nginx:latest", f"oci:{Path('oci-dir')}"]

    captured.clear()
    await image_ops._run_skopeo_copy(
        object(), "docker.io/library/nginx:latest", Path("oci-dir"), True, platform="linux/amd64"
    )
    cmd = captured[0]
    assert "--override-os=linux" in cmd and "--override-arch=amd64" in cmd
    assert not any(part.startswith("--override-variant") for part in cmd)


@pytest.mark.asyncio
async def test_export_handler_uses_selected_platform_for_copy_result_and_sidecar(db_session, bundle_env, monkeypatch):
    created = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="docker.io/library/nginx:latest", platform="linux/arm64"),
    )
    task = db_session.get(SyncTask, created["task"]["id"])
    captured: dict = {}

    async def fake_copy(ctx, source, oci_dir, tls_verify, platform=None):
        captured["source"] = source
        captured["platform"] = platform
        (oci_dir / "blobs" / "sha256").mkdir(parents=True)
        (oci_dir / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}', encoding="utf-8")
        (oci_dir / "blobs" / "sha256" / "abc").write_bytes(b"single-arch-blob")

    # A single-arch OCI layout has a plain manifest (no manifests[] list).
    raw = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": "sha256:abc", "size": 17},
        }
    ).encode()

    async def fake_inspect(ctx, oci_dir):
        return raw

    monkeypatch.setattr(image_ops, "_run_skopeo_copy", fake_copy)
    monkeypatch.setattr(image_ops, "_run_skopeo_inspect", fake_inspect)

    result = await image_ops.run_image_bundle_export(task, OperationContext(task.id))
    assert result["success"] is True
    assert captured["platform"] == "linux/arm64"
    assert result["result"]["platforms"] == ["linux/arm64"]
    assert result["result"]["manifest_digest"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert result["result"]["tar_sha256"].startswith("sha256:")

    listing = image_service.list_bundles(db_session)
    assert listing["total"] == 1
    bundle = listing["items"][0]
    assert bundle["bundle_name"] == created["bundle_name"]
    assert bundle["state"] == "exported"
    assert bundle["platforms"] == ["linux/arm64"]
    sidecar = json.loads(Path(bundle["sidecar_path"]).read_text(encoding="utf-8"))
    assert sidecar["platforms"] == ["linux/arm64"]
    assert sidecar["manifest_digest"] == result["result"]["manifest_digest"]
    assert sidecar["tar_sha256"] == result["result"]["tar_sha256"]


@pytest.mark.asyncio
async def test_export_handler_rejects_tampered_platform_before_copy(db_session, bundle_env, monkeypatch):
    task = _new_task(
        db_session,
        spec={"source_image": "docker.io/library/nginx:latest", "bundle_name": "bad-platform", "platform": "../escape"},
    )

    async def should_not_run(*args, **kwargs):
        raise AssertionError("copy must not run for an invalid platform")

    monkeypatch.setattr(image_ops, "_run_skopeo_copy", should_not_run)
    result = await image_ops.run_image_bundle_export(task, OperationContext(task.id))
    assert result["success"] is False and "架构参数不合法" in result["error"]


class FakeProbeProc:
    def __init__(self, stdout: bytes = b"", stderr: bytes = b"", returncode: int = 0):
        self._stdout = stdout
        self._stderr = stderr
        self._returncode = returncode
        self.returncode = None
        self.killed = False

    async def communicate(self):
        self.returncode = self._returncode
        return self._stdout, self._stderr

    def kill(self):
        self.killed = True
        self.returncode = -9

    async def wait(self):
        return self.returncode if self.returncode is not None else self._returncode


@pytest.mark.asyncio
async def test_inspect_image_platforms_parses_manifest_list_and_orders_stably(monkeypatch):
    captured: list[tuple[tuple, dict]] = []
    payload = {
        "manifests": [
            {"platform": {"os": "linux", "architecture": "arm64", "variant": "v8"}},
            {"platform": {"os": "unknown", "architecture": "unknown"}},
            {"platform": {"os": "linux", "architecture": "amd64"}},
            {"platform": {"os": "linux", "architecture": "arm", "variant": "v7"}},
            {"platform": {"os": "linux", "architecture": "arm64", "variant": "v8"}},
            {"platform": {"os": "windows", "architecture": "amd64"}},
            {"platform": {"os": "linux", "architecture": "unknown"}},
            {"no_platform": True},
        ]
    }

    async def fake_exec(*cmd, **kwargs):
        captured.append((cmd, kwargs))
        return FakeProbeProc(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(image_ops.asyncio, "create_subprocess_exec", fake_exec)
    platforms = await image_ops.inspect_image_platforms("docker.io/library/nginx:latest", tls_verify=False)

    assert platforms == ["linux/amd64", "linux/arm64/v8", "linux/arm/v7", "windows/amd64"]
    cmd = list(captured[0][0])
    assert cmd[:2] == [settings.SKOPEO_PATH, "inspect"]
    assert "--raw" in cmd
    assert "--tls-verify=false" in cmd
    assert cmd[-1] == "docker://docker.io/library/nginx:latest"


@pytest.mark.asyncio
async def test_inspect_image_platforms_uses_authfile_and_tls_by_default(monkeypatch, tmp_path):
    authfile = tmp_path / "auth.json"
    authfile.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(settings, "REGISTRY_AUTH_FILE", str(authfile))
    captured: list[list[str]] = []

    async def fake_exec(*cmd, **kwargs):
        captured.append(list(cmd))
        return FakeProbeProc(b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json"}')

    monkeypatch.setattr(image_ops.asyncio, "create_subprocess_exec", fake_exec)
    platforms = await image_ops.inspect_image_platforms("docker.io/library/nginx:latest")
    assert platforms == []
    cmd = captured[0]
    assert f"--authfile={authfile}" in cmd
    assert "--tls-verify=false" not in cmd


@pytest.mark.asyncio
async def test_inspect_image_platforms_rejects_invalid_reference(monkeypatch):
    async def should_not_spawn(*args, **kwargs):
        raise AssertionError("subprocess must not be started for an invalid reference")

    monkeypatch.setattr(image_ops.asyncio, "create_subprocess_exec", should_not_spawn)
    for bad in [
        "docker.io/library/nginx; rm -rf /",
        "docker.io/library/nginx && id",
        "docker.io/library/nginx:latest;id",
        "docker.io/../nginx:latest",
        "docker.io/library/nginx --debug",
        "",
    ]:
        with pytest.raises(ValueError):
            await image_ops.inspect_image_platforms(bad)


@pytest.mark.asyncio
async def test_inspect_image_platforms_command_failure_raises_readable_error(monkeypatch):
    async def fake_exec(*cmd, **kwargs):
        return FakeProbeProc(stderr=b"unauthorized: authentication required\n", returncode=1)

    monkeypatch.setattr(image_ops.asyncio, "create_subprocess_exec", fake_exec)
    with pytest.raises(image_ops.PlatformProbeError) as captured:
        await image_ops.inspect_image_platforms("docker.io/library/nginx:latest")
    assert "unauthorized" in str(captured.value)


@pytest.mark.asyncio
async def test_inspect_image_platforms_timeout_kills_process(monkeypatch):
    class HangingProc(FakeProbeProc):
        async def communicate(self):
            await asyncio.sleep(10)

    proc = HangingProc()
    killed: list[bool] = []

    async def fake_exec(*cmd, **kwargs):
        return proc

    def fake_kill(process):
        killed.append(True)
        process.kill()

    monkeypatch.setattr(image_ops.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(image_ops, "PLATFORM_PROBE_TIMEOUT", 0.02)
    monkeypatch.setattr(image_ops, "_kill_process_tree", fake_kill)
    with pytest.raises(image_ops.PlatformProbeError, match="超时"):
        await image_ops.inspect_image_platforms("docker.io/library/nginx:latest")
    assert killed == [True] and proc.killed is True


def test_bundle_platforms_api_returns_image_and_platforms(client, monkeypatch):
    async def fake_inspect(reference, tls_verify=True):
        assert reference == "docker.io/library/nginx:latest"
        assert tls_verify is False
        return ["linux/amd64", "linux/arm64"]

    monkeypatch.setattr(bundle_controller.bundle_ops, "inspect_image_platforms", fake_inspect)
    response = client.get(
        "/api/images/bundle-platforms",
        params={"image": "docker.io/library/nginx:latest", "tls_verify": "false"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "image": "docker.io/library/nginx:latest",
        "platforms": ["linux/amd64", "linux/arm64"],
    }


def test_bundle_platforms_api_invalid_image_returns_422(client):
    response = client.get(
        "/api/images/bundle-platforms",
        params={"image": "docker.io/library/nginx; rm -rf /"},
    )
    assert response.status_code == 422
    assert "镜像引用格式不合法" in response.json()["detail"]


def test_bundle_platforms_api_probe_error_returns_502(client, monkeypatch):
    async def failing_probe(reference, tls_verify=True):
        raise image_ops.PlatformProbeError("探测镜像架构失败（退出码 1）：unauthorized")

    monkeypatch.setattr(bundle_controller.bundle_ops, "inspect_image_platforms", failing_probe)
    response = client.get(
        "/api/images/bundle-platforms",
        params={"image": "docker.io/library/nginx:latest"},
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "探测镜像架构失败（退出码 1）：unauthorized"


# ── export TLS switch metadata and x509 hints (issue #13) ─────────────────


def test_create_export_task_persists_real_tls_values(db_session, bundle_env):
    created = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="registry.example.internal/team/app:v1", tls_verify=False),
    )
    task = db_session.get(SyncTask, created["task"]["id"])
    assert task.src_tls_verify is False and task.dest_tls_verify is False
    assert task.spec["tls_verify"] is False
    assert created["task"]["src_tls_verify"] is False
    assert created["task"]["dest_tls_verify"] is False

    secure = image_service.create_export_task(
        db_session,
        ImageExportRequest(source_image="docker.io/library/nginx:latest"),
    )
    secure_task = db_session.get(SyncTask, secure["task"]["id"])
    assert secure_task.src_tls_verify is True and secure_task.dest_tls_verify is True
    assert secure["task"]["src_tls_verify"] is True


def test_tls_error_hint_is_added_once():
    raw = "skopeo copy failed (exit 1): x509: certificate is valid for ingress.local, not registry.example.internal"
    hinted = image_ops._tls_error_hint(raw)
    assert "关闭 TLS 校验" in hinted and raw in hinted
    assert image_ops._tls_error_hint(hinted) == hinted
    assert image_ops._tls_error_hint("镜像不存在") == "镜像不存在"


@pytest.mark.asyncio
async def test_inspect_image_platforms_x509_error_suggests_disabling_tls(monkeypatch):
    async def fake_exec(*cmd, **kwargs):
        return FakeProbeProc(
            stderr=b'Get "https://registry.example.internal/v2/": tls: failed to verify certificate: x509: certificate is valid for ingress.local',
            returncode=1,
        )

    monkeypatch.setattr(image_ops.asyncio, "create_subprocess_exec", fake_exec)
    with pytest.raises(image_ops.PlatformProbeError) as excinfo:
        await image_ops.inspect_image_platforms("registry.example.internal/team/app:v1", tls_verify=True)
    assert "探测镜像架构失败" in str(excinfo.value)
    assert "关闭 TLS 校验" in str(excinfo.value)


@pytest.mark.asyncio
async def test_copy_x509_error_suggests_disabling_tls(monkeypatch):
    async def fake_stream(cmd, ctx, *, capture_stdout=False):
        return 1, "", "tls: failed to verify certificate: x509: certificate signed by unknown authority"

    monkeypatch.setattr(image_ops, "_stream_process", fake_stream)
    with pytest.raises(RuntimeError) as excinfo:
        await image_ops._run_skopeo_copy(OperationContext(1), "registry.example.internal/team/app:v1", Path("oci"), True)
    assert "skopeo copy failed" in str(excinfo.value)
    assert "关闭 TLS 校验" in str(excinfo.value)
