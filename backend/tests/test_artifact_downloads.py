"""Browser download endpoints for offline image bundles and local model files.

These tests drive the real FastAPI app through ``TestClient`` so URL routing,
path-parameter decoding (including ``public:`` model ids and percent-encoded
paths) and the actual streaming response headers are all exercised.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, unquote

import pytest

from app.config import settings
from app.features.artifacts import download_controller as downloads
from app.features.models.orm import ImageBundle, ModelAsset

TAR_BYTES = b"\x00MIRRORX-RAW-TAR-BYTES\xff\xfe" + bytes(range(256)) * 3
SIDECAR_BYTES = json.dumps(
    {"schema": "mirrorx-image-bundle/v1", "bundle_name": "demo-bundle-1.0", "备注": "中文内容"},
    ensure_ascii=False,
    indent=2,
).encode("utf-8")


# ── Fixtures / helpers ─────────────────────────────────────────


@pytest.fixture
def roots(tmp_path, monkeypatch):
    """Isolated model root + image store configured through the real Settings."""
    model_root = tmp_path / "models"
    model_root.mkdir()
    store = tmp_path / "image-store"
    (store / "exports").mkdir(parents=True)
    monkeypatch.setattr(settings, "MODEL_ROOT", str(model_root))
    monkeypatch.setattr(settings, "IMAGE_STORE_PATH", str(store))
    return SimpleNamespace(tmp=tmp_path, model_root=model_root, store=store)


def _encoded_model_id(model_id: str) -> str:
    return quote(model_id, safe="")


def model_file_url(model_id: str, file_path: str) -> str:
    encoded_path = "/".join(quote(part, safe="") for part in file_path.split("/"))
    return f"/api/models/{_encoded_model_id(model_id)}/files/{encoded_path}"


def filename_from_disposition(header: str) -> str:
    """Decode the RFC 6266 / RFC 5987 Content-Disposition set by FileResponse."""
    assert header.startswith("attachment"), header
    if "filename*=utf-8''" in header:
        return unquote(header.split("filename*=utf-8''", 1)[1].split(";", 1)[0].strip())
    assert 'filename="' in header, header
    return header.split('filename="', 1)[1].split('"', 1)[0]


def make_model(root: Path, name: str = "Qwen3-8B") -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "config.json").write_text('{"model_type": "qwen3"}', encoding="utf-8")
    (directory / "model.safetensors").write_bytes(bytes(range(256)) * 8)
    subdir = directory / "subdir"
    subdir.mkdir()
    (subdir / "tokenizer config.json").write_bytes(b'{"tokenizer": "BPE"}')
    (directory / "中文 说明.txt").write_text("模型说明内容", encoding="utf-8")
    # MirrorX-managed metadata that must never be downloadable.
    (directory / ".mirrorx.json").write_text(
        '{"managed_by": "MirrorX", "secret": "MANAGED-META-SECRET"}', encoding="utf-8"
    )
    (directory / ".mirrorx-integrity.json").write_text(
        '{"schema": "mirrorx-integrity/v1", "secret": "INTEGRITY-META-SECRET"}', encoding="utf-8"
    )
    (subdir / ".mirrorx-integrity.json").write_text('{"secret": "SUBDIR-META-SECRET"}', encoding="utf-8")
    hidden_dir = directory / ".secret"
    hidden_dir.mkdir()
    (hidden_dir / "notes.txt").write_text("HIDDEN-DIR-SECRET", encoding="utf-8")
    return directory


def add_bundle(
    db_session,
    store: Path,
    *,
    name: str = "demo-bundle-1.0",
    state: str = "exported",
    tar_data: bytes | None = TAR_BYTES,
    sidecar_data: bytes | None = SIDECAR_BYTES,
    write_files: bool = True,
    export_path: str | None = None,
    sidecar_path: str | None = None,
) -> ImageBundle:
    exports = store / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    if write_files:
        (exports / f"{name}.tar").write_bytes(tar_data if tar_data is not None else TAR_BYTES)
        (exports / f"{name}.json").write_bytes(sidecar_data if sidecar_data is not None else SIDECAR_BYTES)
    row = ImageBundle(
        bundle_name=name,
        source_ref="docker.io/library/nginx:latest",
        state=state,
        export_path=str(exports / f"{name}.tar") if export_path is None else export_path,
        sidecar_path=str(exports / f"{name}.json") if sidecar_path is None else sidecar_path,
        size_bytes=len(TAR_BYTES),
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


def assert_denied(response, *secrets: bytes) -> None:
    assert response.status_code in (400, 403, 404, 422), (
        response.status_code,
        response.headers.get("content-type"),
        response.text[:200],
    )
    for secret in secrets:
        assert secret not in response.content


# ── Offline image bundles ──────────────────────────────────────


def test_bundle_tar_and_sidecar_are_streamed_as_attachments(client, db_session, roots):
    row = add_bundle(db_session, roots.store)
    tar_url = f"/api/images/bundles/{row.id}/download/tar"
    sidecar_url = f"/api/images/bundles/{row.id}/download/sidecar"

    tar = client.get(tar_url)
    assert tar.status_code == 200
    assert tar.content == TAR_BYTES
    assert tar.headers["content-type"] == "application/x-tar"
    assert tar.headers["content-length"] == str(len(TAR_BYTES))
    assert tar.headers["content-disposition"] == 'attachment; filename="demo-bundle-1.0.tar"'
    assert tar.headers["accept-ranges"] == "bytes"
    assert "default-src 'none'" in tar.headers["content-security-policy"]
    assert tar.headers["x-content-type-options"] == "nosniff"

    sidecar = client.get(sidecar_url)
    assert sidecar.status_code == 200
    assert sidecar.content == SIDECAR_BYTES
    assert json.loads(sidecar.content)["备注"] == "中文内容"
    assert sidecar.headers["content-type"] == "application/json"
    assert sidecar.headers["content-length"] == str(len(SIDECAR_BYTES))
    assert sidecar.headers["content-disposition"] == 'attachment; filename="demo-bundle-1.0.json"'
    assert sidecar.headers["accept-ranges"] == "bytes"

    # Starlette FileResponse supports Range out of the box (large tar downloads).
    partial = client.get(tar_url, headers={"Range": "bytes=4-15"})
    assert partial.status_code == 206
    assert partial.content == TAR_BYTES[4:16]
    assert partial.headers["content-range"] == f"bytes 4-15/{len(TAR_BYTES)}"
    assert partial.headers["content-disposition"] == 'attachment; filename="demo-bundle-1.0.tar"'

    # Existing bundle detail route still answers with JSON (new sub-routes don't shadow it).
    detail = client.get(f"/api/images/bundles/{row.id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == row.id and detail.json()["state"] == "exported"


def test_bundle_download_utf8_filename_is_header_safe(client, db_session, roots):
    name = "离线镜像包 中文-test"
    row = add_bundle(db_session, roots.store, name=name)

    tar = client.get(f"/api/images/bundles/{row.id}/download/tar")
    assert tar.status_code == 200
    disposition = tar.headers["content-disposition"]
    assert disposition.startswith("attachment; filename*=utf-8''")
    assert filename_from_disposition(disposition) == f"{name}.tar"
    assert tar.headers["content-type"] == "application/x-tar"

    sidecar = client.get(f"/api/images/bundles/{row.id}/download/sidecar")
    assert sidecar.status_code == 200
    assert filename_from_disposition(sidecar.headers["content-disposition"]) == f"{name}.json"

    # A poisoned bundle name must never inject header lines or path separators.
    safe_tar = roots.store / "exports" / "safe-name.tar"
    safe_sidecar = roots.store / "exports" / "safe-name.json"
    safe_tar.write_bytes(TAR_BYTES)
    safe_sidecar.write_bytes(SIDECAR_BYTES)
    evil = add_bundle(
        db_session,
        roots.store,
        name="evil\r\nX-Injected: 1/../../oops",
        write_files=False,
        export_path=str(safe_tar),
        sidecar_path=str(safe_sidecar),
    )
    evil_resp = client.get(f"/api/images/bundles/{evil.id}/download/tar")
    assert evil_resp.status_code == 200
    assert evil_resp.content == TAR_BYTES
    injected = evil_resp.headers["content-disposition"]
    assert "\r" not in injected and "\n" not in injected
    assert "X-Injected" not in evil_resp.headers
    decoded = filename_from_disposition(injected)
    assert "/" not in decoded and "\\" not in decoded and "\r" not in decoded and "\n" not in decoded
    assert decoded.endswith(".tar")


def test_bundle_only_downloads_exported_complete_bundles(client, db_session, roots):
    exporting = add_bundle(db_session, roots.store, name="still-exporting", state="exporting")
    for kind in ("tar", "sidecar"):
        resp = client.get(f"/api/images/bundles/{exporting.id}/download/{kind}")
        assert resp.status_code == 409
        assert "导出中" in resp.json()["detail"]
        assert TAR_BYTES not in resp.content

    failed = add_bundle(db_session, roots.store, name="failed-export", state="failed")
    resp = client.get(f"/api/images/bundles/{failed.id}/download/tar")
    assert resp.status_code == 409 and "失败" in resp.json()["detail"]
    assert client.get(f"/api/images/bundles/{failed.id}/download/sidecar").status_code == 409

    # Exported but the files were cleaned up / never written.
    missing = add_bundle(db_session, roots.store, name="files-missing", state="exported", write_files=False)
    for kind in ("tar", "sidecar"):
        resp = client.get(f"/api/images/bundles/{missing.id}/download/{kind}")
        assert resp.status_code == 404
        assert "不存在" in resp.json()["detail"]
        assert TAR_BYTES not in resp.content

    # Exported but the row has no recorded path at all.
    no_paths = add_bundle(
        db_session, roots.store, name="no-paths", state="exported", write_files=False, export_path="", sidecar_path=None
    )
    assert client.get(f"/api/images/bundles/{no_paths.id}/download/tar").status_code == 404
    assert client.get(f"/api/images/bundles/{no_paths.id}/download/sidecar").status_code == 404

    # Exported but the recorded path is a directory, not a file.
    directory_row = add_bundle(
        db_session,
        roots.store,
        name="dir-recorded",
        state="exported",
        write_files=False,
        export_path=str(roots.store / "exports"),
        sidecar_path=str(roots.store / "exports"),
    )
    assert client.get(f"/api/images/bundles/{directory_row.id}/download/tar").status_code == 404
    assert client.get(f"/api/images/bundles/{directory_row.id}/download/sidecar").status_code == 404

    # Unknown bundle id.
    assert client.get("/api/images/bundles/999999/download/tar").status_code == 404
    assert client.get("/api/images/bundles/999999/download/sidecar").status_code == 404


def test_bundle_recorded_paths_must_stay_inside_store_root(client, db_session, roots):
    outside_tar = roots.tmp / "outside-secret.tar"
    outside_tar.write_bytes(b"OUTSIDE-STORE-SECRET-TAR")
    outside_sidecar = roots.tmp / "outside-secret.json"
    outside_sidecar.write_bytes(b'{"secret": "OUTSIDE-STORE-SECRET-JSON"}')

    # Absolute recorded paths outside the store root.
    row = add_bundle(
        db_session,
        roots.store,
        name="poisoned-absolute",
        state="exported",
        export_path=str(outside_tar),
        sidecar_path=str(outside_sidecar),
    )
    for kind, secret in (("tar", b"OUTSIDE-STORE-SECRET-TAR"), ("sidecar", b"OUTSIDE-STORE-SECRET-JSON")):
        resp = client.get(f"/api/images/bundles/{row.id}/download/{kind}")
        assert resp.status_code == 403
        assert "不在受管存储目录内" in resp.json()["detail"]
        assert secret not in resp.content

    # Traversal in the recorded path that resolves outside the store root.
    traversal = str(roots.store / "exports" / ".." / ".." / "outside-secret.tar")
    traversal_row = add_bundle(
        db_session,
        roots.store,
        name="poisoned-traversal",
        state="exported",
        export_path=traversal,
        sidecar_path=str(roots.store / "exports" / ".." / ".." / "outside-secret.json"),
    )
    for kind, secret in (("tar", b"OUTSIDE-STORE-SECRET-TAR"), ("sidecar", b"OUTSIDE-STORE-SECRET-JSON")):
        resp = client.get(f"/api/images/bundles/{traversal_row.id}/download/{kind}")
        assert resp.status_code == 403
        assert secret not in resp.content

    # One poisoned field doesn't block the other, valid field.
    mixed = add_bundle(
        db_session,
        roots.store,
        name="mixed-paths",
        state="exported",
        export_path=str(outside_tar),
        sidecar_path=None,
    )
    assert client.get(f"/api/images/bundles/{mixed.id}/download/tar").status_code == 403
    assert client.get(f"/api/images/bundles/{mixed.id}/download/sidecar").status_code == 200
    assert client.get(f"/api/images/bundles/{mixed.id}/download/sidecar").content == SIDECAR_BYTES


def test_bundle_symlink_escape_and_unconfigured_store(client, db_session, roots, monkeypatch):
    # A store-internal symlink pointing at a file outside the store is refused.
    outside = roots.tmp / "linked-secret.tar"
    outside.write_bytes(b"LINKED-OUTSIDE-SECRET")
    link = roots.store / "exports" / "link.tar"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        link = None
    if link is not None:
        row = add_bundle(
            db_session, roots.store, name="symlinked-tar", state="exported", export_path=str(link), sidecar_path=None
        )
        resp = client.get(f"/api/images/bundles/{row.id}/download/tar")
        assert resp.status_code == 403
        assert b"LINKED-OUTSIDE-SECRET" not in resp.content

    # Unconfigured IMAGE_STORE_PATH → 503 (never a 500 or a fallback path).
    row = add_bundle(db_session, roots.store, name="store-toggle")
    url = f"/api/images/bundles/{row.id}/download/tar"
    monkeypatch.setattr(settings, "IMAGE_STORE_PATH", "")
    for kind in ("tar", "sidecar"):
        resp = client.get(f"/api/images/bundles/{row.id}/download/{kind}")
        assert resp.status_code == 503
        assert "IMAGE_STORE_PATH" in resp.json()["detail"]
        assert TAR_BYTES not in resp.content
    monkeypatch.setattr(settings, "IMAGE_STORE_PATH", str(roots.store))
    assert client.get(url).status_code == 200


# ── Local model files ──────────────────────────────────────────


def test_model_files_download_directly_with_subdirs_unicode_and_headers(client, roots):
    make_model(roots.model_root, "Qwen3-8B")
    make_model(roots.model_root, "faster-whisper-tiny")

    refresh = client.post("/api/models/refresh")
    assert refresh.status_code == 200 and refresh.json()["count"] == 2

    # Existing model detail/list APIs keep working next to the new nested route.
    detail = client.get("/api/models/public%3AQwen3-8B")
    assert detail.status_code == 200
    assert detail.json()["id"] == "public:Qwen3-8B" and "files" in detail.json()
    listing = client.get("/api/models", params={"q": "Qwen"})
    assert listing.status_code == 200 and listing.json()["total"] == 1

    # Top-level ASCII file.
    config = client.get(model_file_url("public:Qwen3-8B", "config.json"))
    assert config.status_code == 200
    assert config.content == b'{"model_type": "qwen3"}'
    assert config.headers["content-type"] == "application/json"
    assert config.headers["content-length"] == str(len(config.content))
    assert config.headers["content-disposition"] == 'attachment; filename="config.json"'
    assert config.headers["accept-ranges"] == "bytes"
    assert "default-src 'none'" in config.headers["content-security-policy"]
    assert config.headers["x-content-type-options"] == "nosniff"

    # Nested file with a space in the name (encoded by the frontend helper).
    tokenizer = client.get(model_file_url("public:Qwen3-8B", "subdir/tokenizer config.json"))
    assert tokenizer.status_code == 200
    assert tokenizer.content == b'{"tokenizer": "BPE"}'
    assert tokenizer.headers["content-type"] == "application/json"
    disposition = tokenizer.headers["content-disposition"]
    assert disposition.startswith("attachment; filename*=utf-8''")
    assert filename_from_disposition(disposition) == "tokenizer config.json"

    # Chinese + space in the basename → UTF-8 filename* parameter.
    chinese = client.get(model_file_url("public:Qwen3-8B", "中文 说明.txt"))
    assert chinese.status_code == 200
    assert chinese.content.decode("utf-8") == "模型说明内容"
    assert chinese.headers["content-type"].startswith("text/plain")
    disposition = chinese.headers["content-disposition"]
    assert disposition.startswith("attachment; filename*=utf-8''")
    assert filename_from_disposition(disposition) == "中文 说明.txt"
    assert chinese.headers["content-length"] == str(len(chinese.content))

    # Binary weights: exact bytes, octet-stream fallback, Range streaming.
    binary = client.get(model_file_url("public:Qwen3-8B", "model.safetensors"))
    expected = bytes(range(256)) * 8
    assert binary.status_code == 200
    assert binary.content == expected
    assert binary.headers["content-type"] == "application/octet-stream"
    assert binary.headers["content-disposition"] == 'attachment; filename="model.safetensors"'
    assert binary.headers["content-length"] == str(len(expected))
    partial = client.get(
        model_file_url("public:Qwen3-8B", "model.safetensors"), headers={"Range": "bytes=10-19"}
    )
    assert partial.status_code == 206
    assert partial.content == expected[10:20]
    assert partial.headers["content-range"] == f"bytes 10-19/{len(expected)}"

    # Bare model id (without the public: prefix) resolves like the detail API.
    bare = client.get(model_file_url("Qwen3-8B", "config.json"))
    assert bare.status_code == 200 and bare.content == b'{"model_type": "qwen3"}'
    # The second model, id with colon, still resolves to its own directory.
    other = client.get(model_file_url("public:faster-whisper-tiny", "subdir/tokenizer config.json"))
    assert other.status_code == 200 and other.content == b'{"tokenizer": "BPE"}'


def test_model_download_rejects_traversal_absolute_unc_drive_and_hidden_paths(client, roots):
    make_model(roots.model_root, "safe-model")
    make_model(roots.model_root, "other-model")
    (roots.model_root / "other-model" / "secret.txt").write_bytes(b"OTHER-MODEL-SECRET")
    # Outside the requested model directory (but still inside MODEL_ROOT and outside it).
    (roots.model_root / "outside-secret.txt").write_bytes(b"ROOT-LEVEL-SECRET")
    (roots.tmp / "outside-secret.txt").write_bytes(b"TMP-OUTSIDE-SECRET")
    # Management metadata with an unusual suffix and a top-level hidden file.
    (roots.model_root / "safe-model" / ".mirrorx.json.tmp-abc").write_text("META-TMP-SECRET", encoding="utf-8")
    (roots.model_root / "safe-model" / ".env").write_text("DOTFILE-SECRET", encoding="utf-8")

    assert client.post("/api/models/refresh").json()["count"] == 2
    base = f"/api/models/{_encoded_model_id('public:safe-model')}/files/"

    secrets = (
        b"OTHER-MODEL-SECRET",
        b"ROOT-LEVEL-SECRET",
        b"TMP-OUTSIDE-SECRET",
        b"MANAGED-META-SECRET",
        b"INTEGRITY-META-SECRET",
        b"SUBDIR-META-SECRET",
        b"META-TMP-SECRET",
        b"HIDDEN-DIR-SECRET",
        b"DOTFILE-SECRET",
        b"root:x:0:0",
    )

    attacks = [
        # relative traversal (literal and percent-encoded variants)
        "../outside-secret.txt",
        "../other-model/secret.txt",
        "..%2Foutside-secret.txt",
        "..%2fother-model%2fsecret.txt",
        "%2e%2e%2foutside-secret.txt",
        "%2e%2e/outside-secret.txt",
        "subdir/../../outside-secret.txt",
        "subdir%2F..%2F..%2Foutside-secret.txt",
        "subdir/%2e%2e/%2e%2e/outside-secret.txt",
        # backslash / mixed-separator traversal
        "..%5Coutside-secret.txt",
        "subdir%5C..%5C..%5Coutside-secret.txt",
        "subdir%5Csubdir%2F..%2F..%2F..%2Foutside-secret.txt",
        # absolute POSIX path
        "%2Fetc%2Fpasswd",
        "%2F" + quote(str(roots.tmp / "outside-secret.txt"), safe=""),
        # Windows drive-letter and drive-relative paths
        "C:%5CWindows%5Cwin.ini",
        "C:%2FWindows%2Fwin.ini",
        "C:secret.txt",
        # UNC / network paths
        "%5C%5Cserver%5Cshare%5Csecret.txt",
        "%2F%2Fserver%2Fshare%2Fsecret.txt",
        # hidden files, MirrorX metadata, hidden directories, alias tricks
        ".mirrorx.json",
        ".mirrorx-integrity.json",
        "%2Emirrorx.json",
        "%2emirrorx-integrity.json",
        ".MIRRORX.JSON",
        ".MirrorX-Integrity.JSON",
        "subdir/.mirrorx-integrity.json",
        ".mirrorx.json.tmp-abc",
        ".mirrorx.json%20",
        ".mirrorx.json.",
        ".env",
        ".secret/notes.txt",
        # malformed relative forms (dot segments must be percent-encoded so the
        # HTTP client cannot normalize them away before they reach the server;
        # literal "../x" is normalized to a non-matching route by httpx → 404)
        "subdir//tokenizer%20config.json",
        "subdir/%2E/tokenizer%20config.json",
        "subdir%2F.%2Ftokenizer%20config.json",
        "config.json%00.txt",
    ]
    for attack in attacks:
        resp = client.get(base + attack)
        assert_denied(resp, *secrets)

    # Double slash in the URL path (path parameter receives a leading "/").
    assert_denied(client.get(base + "/etc/passwd"), *secrets)
    assert_denied(client.get(base + "/" + str(roots.tmp / "outside-secret.txt").replace("\\", "/")), *secrets)

    # Sanity: the legitimate sibling file inside the same model directory still works,
    # so the rejections above are caused by validation, not a broken route.
    ok = client.get(base + "subdir/tokenizer%20config.json")
    assert ok.status_code == 200 and ok.content == b'{"tokenizer": "BPE"}'
    hidden = client.get(base + ".mirrorx.json")
    assert b"MANAGED-META-SECRET" not in hidden.content


def _make_directory_link(link: Path, target: Path) -> None:
    """Create a directory symlink; on Windows fall back to an unprivileged junction."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        try:
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                check=True,
                capture_output=True,
                timeout=30,
            )
            return
        except (OSError, subprocess.SubprocessError):
            pass
    pytest.skip("platform does not permit creating directory symlinks/junctions")


def test_model_download_rejects_directory_link_escaping_model_dir(client, db_session, roots):
    model = make_model(roots.model_root, "linked-model")
    outside_dir = roots.tmp / "outside-dir"
    outside_dir.mkdir()
    (outside_dir / "secret.txt").write_bytes(b"OUTSIDE-DIR-SECRET")
    _make_directory_link(model / "linkdir", outside_dir)

    # Also a model directory that itself is a link pointing outside MODEL_ROOT:
    # the catalog does not index it, but a poisoned index row must not serve it.
    outside_model = roots.tmp / "outside-model"
    outside_model.mkdir()
    (outside_model / "weights.bin").write_bytes(b"OUTSIDE-MODEL-SECRET")

    assert client.post("/api/models/refresh").status_code == 200
    assert client.get("/api/models").status_code == 200

    # Inserted after the scan (a refresh would prune this non-catalogued entry).
    _make_directory_link(roots.model_root / "escape-model", outside_model)
    db_session.add(
        ModelAsset(
            root_id="public",
            dir_name="escape-model",
            path=str(outside_model),
            name="escape-model",
            kind="model",
        )
    )
    db_session.commit()

    linked = client.get(model_file_url("public:linked-model", "linkdir/secret.txt"))
    assert linked.status_code == 403
    assert "outside-dir" not in linked.text  # no filesystem path is echoed
    assert_denied(linked, b"OUTSIDE-DIR-SECRET")

    # Requesting the linked directory itself (a directory, not a file) is rejected too.
    assert_denied(client.get(model_file_url("public:linked-model", "linkdir")), b"OUTSIDE-DIR-SECRET")

    escaped_model = client.get(model_file_url("public:escape-model", "weights.bin"))
    assert escaped_model.status_code == 403
    assert_denied(escaped_model, b"OUTSIDE-MODEL-SECRET")

    # Regular files in the real model directory remain downloadable.
    assert client.get(model_file_url("public:linked-model", "config.json")).status_code == 200


def test_model_download_rejects_file_symlinks_dangling_links_and_dir_targets(client, roots):
    model = make_model(roots.model_root, "symlink-model")
    outside_file = roots.tmp / "linked-outside.txt"
    outside_file.write_bytes(b"LINKED-FILE-OUTSIDE-SECRET")
    try:
        os.symlink(outside_file, model / "escape.txt")
        os.symlink(model / "config.json", model / "inside-link.json")
        os.symlink(model / "missing-target.txt", model / "dangling.txt")
        os.symlink(model / "subdir", model / "dirlink.txt", target_is_directory=True)
        # In-model symlinks that alias hidden files/directories must not expose them.
        os.symlink(model / ".mirrorx.json", model / "cloud-config.json")
        os.symlink(model / ".mirrorx-integrity.json", model / "checksums.json")
        os.symlink(model / ".secret", model / "cache", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this OS/account does not permit creating file symlinks")

    assert client.post("/api/models/refresh").status_code == 200

    escaped = client.get(model_file_url("public:symlink-model", "escape.txt"))
    assert escaped.status_code == 403
    assert_denied(escaped, b"LINKED-FILE-OUTSIDE-SECRET")
    # A file symlink that is traversed as a directory cannot escape either.
    assert_denied(client.get(model_file_url("public:symlink-model", "escape.txt/config.json")), b"LINKED-FILE-OUTSIDE-SECRET")

    # Aliases to hidden management metadata are refused after resolution too.
    for alias, secret in (
        ("cloud-config.json", b"MANAGED-META-SECRET"),
        ("checksums.json", b"INTEGRITY-META-SECRET"),
        ("cache/notes.txt", b"HIDDEN-DIR-SECRET"),
        ("cache", b"HIDDEN-DIR-SECRET"),
    ):
        resp = client.get(model_file_url("public:symlink-model", alias))
        assert resp.status_code in (403, 404), (alias, resp.status_code)
        assert secret not in resp.content

    dangling = client.get(model_file_url("public:symlink-model", "dangling.txt"))
    assert dangling.status_code == 404
    assert_denied(dangling)

    # A symlink whose target is a directory inside the model dir: not a plain file.
    dir_target = client.get(model_file_url("public:symlink-model", "dirlink.txt"))
    assert dir_target.status_code == 404

    # A symlink that stays inside the model directory and points to a regular file is fine.
    inside = client.get(model_file_url("public:symlink-model", "inside-link.json"))
    assert inside.status_code == 200
    assert inside.content == b'{"model_type": "qwen3"}'
    assert filename_from_disposition(inside.headers["content-disposition"]) == "inside-link.json"


def test_model_download_unknown_model_unknown_file_and_directories(client, roots):
    make_model(roots.model_root, "Only-Model")
    assert client.post("/api/models/refresh").status_code == 200

    unknown_model = client.get(model_file_url("public:no-such-model", "config.json"))
    assert unknown_model.status_code == 404
    assert "模型资产不存在" in unknown_model.json()["detail"]

    unknown_file = client.get(model_file_url("public:Only-Model", "missing.json"))
    assert unknown_file.status_code == 404
    assert "不存在" in unknown_file.json()["detail"]

    # Directories are never downloadable (no listing, no archive of a directory).
    directory = client.get(model_file_url("public:Only-Model", "subdir"))
    assert directory.status_code == 404
    assert "目录" in directory.json()["detail"]
    assert_denied(client.get(model_file_url("public:Only-Model", "subdir/")))
    assert_denied(client.get(f"/api/models/{_encoded_model_id('public:Only-Model')}/files/"))

    # Invalid model ids must not resolve to any row.
    for bad_id in ("public:..", "public:.", "public:", "other-root:Only-Model", "public:Only-Model/subdir"):
        resp = client.get(model_file_url(bad_id, "config.json"))
        assert resp.status_code in (403, 404), (bad_id, resp.status_code)
        assert b"model_type" not in resp.content

    # Unknown model does not trigger a directory listing or leak index contents.
    assert client.get(model_file_url("public:Only-Model", "config.json")).status_code == 200


def test_model_root_unconfigured_or_unavailable_returns_503_without_500(client, roots, monkeypatch):
    make_model(roots.model_root, "Root-Model")
    assert client.post("/api/models/refresh").status_code == 200
    url = model_file_url("public:Root-Model", "config.json")
    assert client.get(url).status_code == 200

    # 1) MODEL_ROOT empty.
    monkeypatch.setattr(settings, "MODEL_ROOT", "")
    resp = client.get(url)
    assert resp.status_code == 503
    assert "MODEL_ROOT" in resp.json()["detail"]

    # 2) MODEL_ROOT points at a directory that does not exist (unmounted volume).
    monkeypatch.setattr(settings, "MODEL_ROOT", str(roots.tmp / "missing-mount"))
    resp = client.get(url)
    assert resp.status_code == 503
    assert "不存在" in resp.json()["detail"] or "未" in resp.json()["detail"]

    # 3) MODEL_ROOT points at a regular file instead of a directory.
    not_a_dir = roots.tmp / "not-a-dir"
    not_a_dir.write_text("x", encoding="utf-8")
    monkeypatch.setattr(settings, "MODEL_ROOT", str(not_a_dir))
    assert client.get(url).status_code == 503

    # 4) MODEL_ROOT exists but listing it raises PermissionError → 503 (not 500).
    monkeypatch.setattr(settings, "MODEL_ROOT", str(roots.model_root))

    def _deny_scandir(*args, **kwargs):
        raise PermissionError("simulated unreadable mount")

    with monkeypatch.context() as patch:
        patch.setattr(downloads.os, "scandir", _deny_scandir)
        resp = client.get(url)
        assert resp.status_code == 503
        assert "不可读" in resp.json()["detail"]
        assert b"model_type" not in resp.content
    assert client.get(url).status_code == 200


def test_download_uses_configured_root_not_stale_path_from_index(client, db_session, roots, monkeypatch, tmp_path):
    make_model(roots.model_root, "stale-model")
    assert client.post("/api/models/refresh").status_code == 200
    row = db_session.query(ModelAsset).filter(ModelAsset.dir_name == "stale-model").one()
    old_dir = Path(row.path)
    assert old_dir.is_dir() and (old_dir / "config.json").is_file()

    # A poisoned/stale row.path is ignored: the directory is always derived from
    # the configured MODEL_ROOT + validated dir_name.
    new_root = tmp_path / "new-model-root"
    new_root.mkdir()
    monkeypatch.setattr(settings, "MODEL_ROOT", str(new_root))
    resp = client.get(model_file_url("public:stale-model", "config.json"))
    assert resp.status_code == 404
    assert b"model_type" not in resp.content and b"qwen3" not in resp.content

    # Once the same model exists under the new root, its own file is served.
    (new_root / "stale-model").mkdir()
    (new_root / "stale-model" / "config.json").write_bytes(b'{"fresh": true}')
    fresh = client.get(model_file_url("public:stale-model", "config.json"))
    assert fresh.status_code == 200
    assert fresh.content == b'{"fresh": true}'

    # A row whose dir_name tries to traverse is treated as an unknown model.
    row.dir_name = ".."
    row.name = ".."
    db_session.commit()
    assert client.get(model_file_url("public:..", "config.json")).status_code in (403, 404)
