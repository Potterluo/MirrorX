"""Image bundle export + read-only registry browsing service."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.features.images.bundle_schemas import ImageExportRequest, clean_platform
from app.features.images.registry_catalog import _is_local_registry, discover_registry, is_excluded_repository
from app.features.models.orm import ImageBundle, RegistryImage
from app.features.sync.discovery import DiscoveryError, list_tags
from app.features.tasks.models import SyncTask
from app.features.tasks.schemas import TaskResponse

logger = logging.getLogger(__name__)


class ImageError(Exception):
    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime | None) -> str | None:
    """ISO-8601 string for a datetime; naive values are UTC (as stored).

    SQLite drops tzinfo on round-trips while the values were written as UTC
    (``_now()`` is aware). Without re-attaching UTC the browser would read a
    naive string as local time and show a non-UTC-offset clock. Already-aware
    values keep their own offset.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def store_root() -> Path:
    raw = (settings.IMAGE_STORE_PATH or "").strip()
    if not raw:
        raise ImageError("IMAGE_STORE_PATH 未配置，无法导出离线镜像包。", 503)
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    return path


def safe_bundle_name(value: str, fallback: str = "image-bundle") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", value or "").strip(".-")
    cleaned = cleaned[:80].strip(".-")
    return cleaned or fallback


def split_image_ref(ref: str) -> tuple[str, str, str]:
    """Return (registry, repository, tag) from a docker-style image ref."""
    text = (ref or "").strip()
    if "@" in text:
        text = text.split("@", 1)[0]
    tag = "latest"
    slash = text.rfind("/")
    colon = text.rfind(":")
    if colon > slash:
        tag = text[colon + 1 :] or "latest"
        text = text[:colon]
    parts = [p for p in text.split("/") if p]
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        registry = parts[0]
        repository = "/".join(parts[1:])
    else:
        registry = "docker.io"
        repository = "/".join(parts)
    return registry, repository, tag


def _registry_key(value: str) -> str:
    """Canonical registry id used for grouping/merging browser entries."""
    host = re.sub(r"^https?://", "", str(value or "").strip().lower()).rstrip("/")
    host = host.split("/", 1)[0]
    if host in {"index.docker.io", "registry-1.docker.io"}:
        host = "docker.io"
    return host


def _known_refs(db: Session) -> list[str]:
    refs: list[str] = []
    for task in db.query(SyncTask).order_by(SyncTask.created_at.desc()).all():
        if (task.kind or "image_sync") not in ("image_sync", "image_repo_sync", "image_bundle_export"):
            continue
        for value in (task.source_image, task.target_image):
            if value and "/" in value and not value.startswith("/") and value not in refs:
                refs.append(value)
    for bundle in db.query(ImageBundle).all():
        if bundle.source_ref and bundle.source_ref not in refs:
            refs.append(bundle.source_ref)
    return refs


def bundles_available() -> bool:
    try:
        store_root()
        return True
    except ImageError:
        return False


def bundle_to_dict(row: ImageBundle) -> dict[str, Any]:
    def _json(value: Any, default: Any) -> Any:
        try:
            parsed = json.loads(value) if value else default
            return parsed if isinstance(parsed, type(default)) else default
        except (TypeError, ValueError):
            return default

    return {
        "id": row.id,
        "bundle_name": row.bundle_name,
        "source_ref": row.source_ref,
        "manifest_digest": row.manifest_digest,
        "platforms": _json(row.platforms_json, []),
        "size_bytes": int(row.size_bytes or 0),
        "state": row.state,
        "oci_path": row.oci_path,
        "export_path": row.export_path,
        "sidecar_path": row.sidecar_path,
        "tar_sha256": row.tar_sha256,
        "blobs": int(row.blobs or 0),
        "task_id": row.task_id,
        "error": row.error,
        "created_at": _iso_utc(row.created_at),
        "finished_at": _iso_utc(row.finished_at),
    }


def list_bundles(db: Session, q: str = "") -> dict[str, Any]:
    needle = (q or "").strip().lower()
    rows = db.query(ImageBundle).order_by(ImageBundle.created_at.desc()).all()
    items = []
    for row in rows:
        if needle and needle not in " ".join([row.bundle_name or "", row.source_ref or "", row.manifest_digest or ""]).lower():
            continue
        items.append(bundle_to_dict(row))
    return {"items": items, "total": len(items), "store_enabled": bundles_available(), "store_path": str(store_root()) if bundles_available() else ""}


def get_bundle(db: Session, bundle_id: int) -> dict[str, Any] | None:
    row = db.get(ImageBundle, bundle_id)
    return bundle_to_dict(row) if row else None


def _unique_bundle_name(db: Session, base: str) -> str:
    candidate = base
    index = 2
    while db.query(ImageBundle).filter(ImageBundle.bundle_name == candidate).first() is not None:
        candidate = f"{base[:75]}-{index}"
        index += 1
    return candidate


def create_export_task(db: Session, payload: ImageExportRequest) -> dict[str, Any]:
    try:
        platform = clean_platform(payload.platform)
    except ValueError as exc:
        raise ImageError(str(exc), 422) from exc
    try:
        root = store_root()
        root.mkdir(parents=True, exist_ok=True)
        (root / "images").mkdir(parents=True, exist_ok=True)
        (root / "exports").mkdir(parents=True, exist_ok=True)
    except ImageError:
        raise
    except OSError as exc:
        raise ImageError(f"无法创建离线镜像包存储目录：{exc}", 503) from exc
    registry, repository, tag = split_image_ref(payload.source_image)
    base = payload.bundle_name or safe_bundle_name(f"{repository.split('/')[-1]}-{tag}")
    bundle_name = _unique_bundle_name(db, base)
    spec = {
        "source_image": payload.source_image,
        "bundle_name": bundle_name,
        "tls_verify": bool(payload.tls_verify),
        "platform": platform,
    }
    task = SyncTask(
        source_image=payload.source_image,
        target_image=f"{bundle_name}.tar",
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
    db.flush()
    bundle = ImageBundle(bundle_name=bundle_name, source_ref=payload.source_image, state="exporting", task_id=task.id)
    db.add(bundle)
    db.commit()
    db.refresh(task)
    return {"task": TaskResponse.model_validate(task).model_dump(), "bundle_name": bundle_name}


def delete_bundle(db: Session, bundle_id: int) -> None:
    row = db.get(ImageBundle, bundle_id)
    if row is None:
        raise ImageError("离线镜像包不存在。", 404)
    if row.state == "exporting":
        raise ImageError("离线镜像包仍在导出中，不能删除。", 409)
    try:
        root = store_root().resolve()
    except ImageError:
        root = None
    allowed_bases = (root / "images", root / "exports") if root is not None else ()
    for candidate in [row.oci_path, row.export_path, row.sidecar_path]:
        if not candidate or root is None:
            continue
        path = Path(candidate).resolve()
        # Only managed bundle roots/files below images/ or exports/ may be
        # removed. Never allow a poisoned row to delete the store root,
        # the images/ directory itself, or unrelated sibling content.
        if not any(path != base and path.is_relative_to(base) for base in allowed_bases):
            logger.warning("Refusing to delete path outside managed bundle directories: %s", path)
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        except OSError as exc:
            raise ImageError(f"删除离线包文件失败：{exc}", 500) from exc
    db.delete(row)
    db.commit()


# ---------- Registry browser (known references + live Registry v2 catalog cache) ----------


def configured_registries() -> list[str]:
    """Return registry hosts from MANAGED_REGISTRIES (comma/JSON list).

    This is the declarative source for the read-only Registry browser. Auth
    credentials live separately in REGISTRY_AUTH_FILE (auth.json); a credential
    file is never treated as a registry inventory.
    """
    raw = (settings.MANAGED_REGISTRIES or "").strip()
    if not raw:
        return []
    entries: list[Any]
    if raw.startswith("["):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("MANAGED_REGISTRIES is not valid JSON; ignoring it")
            return []
        if not isinstance(parsed, list):
            logger.warning("MANAGED_REGISTRIES must be a JSON array; ignoring it")
            return []
        entries = parsed
    else:
        entries = re.split(r"[,;\s]+", raw)
    hosts: list[str] = []
    for entry in entries:
        if isinstance(entry, dict):
            value = entry.get("registry") or entry.get("host") or entry.get("id") or ""
        else:
            value = entry
        host = _registry_key(value)
        if (
            not host
            or any(ch in host for ch in ('"', "'", "\x00", "@", "?", "#", "\\"))
            or any(ch.isspace() or ord(ch) < 32 for ch in host)
        ):
            continue
        if host not in hosts:
            hosts.append(host)
    return hosts


def list_registries(db: Session) -> dict[str, Any]:
    """List only registries explicitly configured in ``MANAGED_REGISTRIES``.

    Task/bundle references ("known refs") are deliberately not an inventory:
    they made the browser noisy and could include arbitrary proxy mirrors.
    ``count`` only counts catalog-discovered image rows for configured hosts.
    """
    configured = configured_registries()
    configured_set = set(configured)
    entries: dict[str, set[tuple[str, str]]] = {}
    for row in db.query(RegistryImage).all():
        if (row.source or "") != "catalog":
            continue
        registry = _registry_key(row.registry)
        repository = row.repository or ""
        if not registry or not repository or registry not in configured_set or is_excluded_repository(repository):
            continue
        entries.setdefault(registry, set()).add((repository, row.tag or "latest"))
    items = []
    for registry in sorted(configured_set):
        items.append(
            {
                "id": registry,
                "label": registry,
                "online": True,
                "count": len(entries.get(registry, ())),
                "configured": True,
                "source": "configured",
                "tls_verify": not _is_local_registry(registry),
            }
        )
    return {"items": items, "total": len(items)}


def list_registry_images(db: Session, registry: str = "", q: str = "") -> dict[str, Any]:
    """List catalog-discovered images for configured registries only."""
    wanted = _registry_key(registry)
    configured_set = set(configured_registries())
    if wanted and wanted not in configured_set:
        return {"items": [], "total": 0, "registry": registry}
    entries: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in db.query(RegistryImage).all():
        if (row.source or "") != "catalog":
            continue
        reg = _registry_key(row.registry)
        repo = row.repository or ""
        tag = row.tag or "latest"
        if not reg or not repo or reg not in configured_set or (wanted and reg != wanted) or is_excluded_repository(repo):
            continue
        key = (reg, repo, tag)
        if key in entries:
            continue
        entries[key] = {
            "id": f"{reg}/{repo}:{tag}",
            "registry": reg,
            "repository": repo,
            "tag": tag,
            "digest": row.digest or "",
            "platforms": _parse_list(row.platforms_json),
            "size_bytes": int(row.size_bytes or 0),
            "updated_at": row.updated_at or "",
            "source": "catalog",
            "last_seen_at": _iso_utc(row.last_seen_at) or "",
        }
    needle = (q or "").strip().lower()
    items = [entry for entry in entries.values() if not needle or needle in f"{entry['registry']}/{entry['repository']}:{entry['tag']}".lower()]
    items.sort(key=lambda item: (item["registry"], item["repository"], item["tag"]))
    return {"items": items, "total": len(items), "registry": registry}


def _parse_list(value: Any) -> list:
    try:
        parsed = json.loads(value) if value else []
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


async def refresh_registry_cache(db: Session, registry: str = "") -> dict[str, Any]:
    """Best-effort live discovery for configured registries only.

    Only ``MANAGED_REGISTRIES`` hosts are queried. Task/bundle references are
    never merged into the browser and no skopeo list-tags probing of known
    references is performed. ``discover_registry`` handles both Registry HTTP
    API v2 ``/v2/_catalog`` and Harbor's REST API v2.0.
    """
    filter_registry = _registry_key(registry) if registry else ""
    configured = configured_registries()
    configured_set = set(configured)
    if filter_registry:
        targets = [filter_registry] if filter_registry in configured_set else []
    else:
        targets = [host for host in configured if host]

    now = _now()
    cached_rows: dict[tuple[str, str, str], RegistryImage] = {}
    for row in db.query(RegistryImage).all():
        repo_name = row.repository or ""
        if not repo_name:
            continue
        key = (_registry_key(row.registry), repo_name, row.tag or "latest")
        cached_rows.setdefault(key, row)

    def _upsert(
        reg: str,
        repo: str,
        tag: str,
        *,
        source: str,
        touch_updated: bool,
        digest: str = "",
        platforms: list[str] | None = None,
        size_bytes: int = 0,
    ) -> bool:
        reg_key = _registry_key(reg)
        tag = tag or "latest"
        if not reg_key or not repo or not tag:
            return False
        key = (reg_key, repo, tag)
        row = cached_rows.get(key)
        if row is None:
            row = RegistryImage(registry=reg_key, repository=repo, tag=tag, source=source)
            db.add(row)
            cached_rows[key] = row
        elif not row.source:
            row.source = source
        if digest:
            row.digest = digest
        if platforms:
            row.platforms_json = json.dumps(platforms, ensure_ascii=False)
        if size_bytes:
            row.size_bytes = int(size_bytes)
        row.last_seen_at = now
        if touch_updated:
            row.updated_at = now.isoformat()
        return True

    refreshed = 0
    errors: list[dict[str, str]] = []
    touched_repo_refs: set[str] = set()
    registries_checked = 0
    discovered_repositories = 0
    excluded_repositories = 0
    for reg in targets:
        registries_checked += 1
        try:
            discovery = await discover_registry(reg)
        except Exception as exc:  # cancellation (BaseException) still propagates
            errors.append({"registry": reg, "error": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        registry_id = _registry_key(discovery.registry) or reg
        for repo in discovery.repositories:
            touched_repo_refs.add(f"{registry_id}/{repo}")
        discovered_repositories += len(discovery.repositories)
        excluded_repositories += int(getattr(discovery, "excluded_repositories", 0) or 0)
        for error in discovery.errors:
            errors.append({str(key): str(value)[:300] for key, value in error.items()})
        for repo, tags in discovery.tags.items():
            for tag in tags:
                if not tag:
                    continue
                detail = getattr(discovery, "tag_details", {}).get(repo, {}).get(str(tag), {})
                if _upsert(
                    registry_id,
                    repo,
                    str(tag),
                    source="catalog",
                    touch_updated=True,
                    digest=str(detail.get("digest") or ""),
                    platforms=list(detail.get("platforms") or []),
                    size_bytes=int(detail.get("size_bytes") or 0),
                ):
                    refreshed += 1

    db.commit()
    return {
        "refreshed": refreshed,
        "errors": errors,
        "repositories": len(touched_repo_refs),
        "registries_checked": registries_checked,
        "discovered_repositories": discovered_repositories,
        "skipped_known_repositories": 0,
        "excluded_repositories": excluded_repositories,
    }
