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

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.features.images import bundle_index
from app.features.images.bundle_schemas import ImageExportRequest, clean_platform
from app.features.images.registry_catalog import _is_local_registry, discover_registry, is_excluded_repository
from app.features.models.orm import RegistryImage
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
    return refs


def bundles_available() -> bool:
    try:
        store_root()
        return True
    except ImageError:
        return False


def _find_export_task_id(db: Session, bundle_name: str) -> int | None:
    task = (
        db.query(SyncTask)
        .filter(
            SyncTask.kind == "image_bundle_export",
            SyncTask.target_image == f"{bundle_name}.tar",
        )
        .order_by(SyncTask.id.desc())
        .first()
    )
    return task.id if task is not None else None


def _export_task_exists(db: Session, task_id: int) -> bool:
    return (
        db.query(SyncTask.id)
        .filter(SyncTask.id == task_id, SyncTask.kind == "image_bundle_export")
        .first()
        is not None
    )


def _load_entries(db: Session, root: Path) -> list[dict[str, Any]]:
    return bundle_index.load_entries(
        root,
        find_task_id=lambda name: _find_export_task_id(db, name),
        task_exists=lambda task_id: _export_task_exists(db, task_id),
    )


def bundle_to_dict(entry: dict[str, Any], root: Path) -> dict[str, Any]:
    data = dict(entry)
    data["platforms"] = list(entry.get("platforms") or [])
    for key in ("oci_path", "export_path", "sidecar_path"):
        relative = entry.get(key)
        data[key] = str((root / relative).resolve()) if relative else None
    return data


def list_bundles(db: Session, q: str = "") -> dict[str, Any]:
    try:
        root = store_root()
    except ImageError:
        return {"items": [], "total": 0, "store_enabled": False, "store_path": ""}
    try:
        entries = _load_entries(db, root)
    except OSError:
        logger.warning("无法读取离线镜像包目录：%s", root, exc_info=True)
        entries = []
    needle = (q or "").strip().lower()
    entries = sorted(
        entries,
        key=lambda item: (item.get("created_at") or "", item.get("id") or 0),
        reverse=True,
    )
    items = []
    for entry in entries:
        data = bundle_to_dict(entry, root)
        if needle and needle not in " ".join([
            data.get("bundle_name") or "",
            data.get("source_ref") or "",
            data.get("manifest_digest") or "",
        ]).lower():
            continue
        items.append(data)
    return {
        "items": items,
        "total": len(items),
        "store_enabled": True,
        "store_path": str(root),
    }


def get_bundle(db: Session, bundle_id: int) -> dict[str, Any] | None:
    try:
        root = store_root()
    except ImageError:
        return None
    try:
        entries = _load_entries(db, root)
    except OSError:
        return None
    entry = next((item for item in entries if item.get("id") == bundle_id), None)
    return bundle_to_dict(entry, root) if entry is not None else None


def _unique_bundle_name(db: Session, root: Path, base: str) -> str:
    try:
        entries = _load_entries(db, root)
    except OSError:
        entries = []
    used = {item["bundle_name"] for item in entries}
    # Reserve names of in-flight export tasks so concurrent exports cannot collide.
    for task in db.query(SyncTask).filter(SyncTask.kind == "image_bundle_export").all():
        if task.last_status in {"queued", "running"} or task.status == "active":
            used.add(Path(task.target_image or "").stem)
    images_root = root / "images"
    if images_root.is_dir():
        used.update(child.name for child in images_root.iterdir() if child.is_dir())
    exports_root = root / "exports"
    if exports_root.is_dir():
        used.update(path.stem for path in exports_root.glob("*.tar"))
        used.update(path.stem for path in exports_root.glob("*.json"))
    candidate = base
    index = 2
    while candidate in used:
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
    bundle_name = _unique_bundle_name(db, root, base)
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
        src_tls_verify=bool(payload.tls_verify),
        dest_tls_verify=bool(payload.tls_verify),
        kind="image_bundle_export",
        spec_json=json.dumps(spec, ensure_ascii=False),
        phase="queued",
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return {"task": TaskResponse.model_validate(task).model_dump(), "bundle_name": bundle_name}


def register_exported_bundle(
    db: Session,
    root: Path,
    *,
    bundle_name: str,
    source_ref: str,
    manifest_digest: str | None,
    platforms: list[str],
    size_bytes: int,
    blobs: int,
    tar_sha256: str | None,
    task_id: int | None,
    created_at: str | None,
    finished_at: str | None,
) -> dict[str, Any]:
    entry = bundle_index.upsert_entry(
        root,
        {
            "bundle_name": bundle_name,
            "source_ref": source_ref,
            "manifest_digest": manifest_digest,
            "platforms": platforms,
            "size_bytes": size_bytes,
            "blobs": blobs,
            "state": "exported",
            "tar_sha256": tar_sha256,
            "task_id": task_id,
            "error": None,
            "created_at": created_at,
            "finished_at": finished_at,
        },
        find_task_id=lambda name: _find_export_task_id(db, name),
        task_exists=lambda id: _export_task_exists(db, id),
    )
    return bundle_to_dict(entry, root)


def delete_bundle(db: Session, bundle_id: int) -> None:
    try:
        root = store_root().resolve()
    except ImageError as exc:
        raise ImageError("离线镜像包不存在。", 404) from exc
    try:
        entries = _load_entries(db, root)
    except OSError as exc:
        raise ImageError(f"读取离线镜像包目录失败：{exc}", 500) from exc
    entry = next((item for item in entries if item.get("id") == bundle_id), None)
    if entry is None:
        raise ImageError("离线镜像包不存在。", 404)
    name = entry["bundle_name"]
    images_dir = (root / "images").resolve()
    exports_dir = (root / "exports").resolve()
    targets = [
        (images_dir, images_dir / name),
        (exports_dir, exports_dir / f"{name}.tar"),
        (exports_dir, exports_dir / f"{name}.json"),
    ]
    for base, target in targets:
        raw_target = (root / target.relative_to(root)) if target.is_absolute() else target
        resolved = raw_target.resolve(strict=False)
        # Only canonical bundle files directly below images/ or exports/ may be
        # removed. Anything else (including poisoned metadata) is refused.
        if resolved == base or resolved.parent != base or not resolved.is_relative_to(root):
            logger.warning("Refusing to delete path outside managed bundle directories: %s", resolved)
            continue
        try:
            if resolved.is_dir():
                shutil.rmtree(resolved)
            elif resolved.exists():
                resolved.unlink()
        except OSError as exc:
            raise ImageError(f"删除离线包文件失败：{exc}", 500) from exc
    remaining = [item for item in entries if item.get("id") != bundle_id]
    try:
        bundle_index.write_entries(root, remaining)
    except OSError as exc:
        raise ImageError(f"更新离线镜像包隐藏索引失败：{exc}", 500) from exc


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


def list_registry_images(
    db: Session,
    registry: str = "",
    q: str = "",
    *,
    page: int = 1,
    page_size: int = 50,
    offset: int | None = None,
) -> dict[str, Any]:
    """List catalog-discovered images for configured registries only.

    ``q`` is applied in SQL; deduplication, ordering and slicing are applied to
    the filtered catalog rows. ``total`` is the filtered total, not page size.
    """
    page = max(1, int(page))
    page_size = max(1, int(page_size))
    start = offset if offset is not None else (page - 1) * page_size
    page = start // page_size + 1
    wanted = _registry_key(registry)
    configured_set = set(configured_registries())
    if wanted and wanted not in configured_set:
        return {
            "items": [],
            "total": 0,
            "registry": registry,
            "page": page,
            "page_size": page_size,
            "pages": 1,
        }
    query = db.query(RegistryImage).filter(RegistryImage.source == "catalog")
    if configured_set:
        query = query.filter(func.lower(RegistryImage.registry).in_(configured_set))
    if wanted:
        query = query.filter(func.lower(RegistryImage.registry) == wanted)
    needle = (q or "").strip().lower()
    if needle:
        text = func.lower(
            RegistryImage.registry + "/" + RegistryImage.repository + ":" + RegistryImage.tag
        )
        query = query.filter(text.contains(needle, autoescape=True))
    entries: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in query.all():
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
    items = sorted(entries.values(), key=lambda item: (item["registry"], item["repository"], item["tag"]))
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    return {
        "items": items[start : start + page_size],
        "total": total,
        "registry": registry,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    }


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
    tag_scanned_repositories = 0
    tag_skipped_repositories = 0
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
        tag_scanned_repositories += int(getattr(discovery, "tag_scanned_repositories", 0) or 0)
        tag_skipped_repositories += int(getattr(discovery, "tag_skipped_repositories", 0) or 0)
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
        "tag_scanned_repositories": tag_scanned_repositories,
        "tag_skipped_repositories": tag_skipped_repositories,
        "tag_truncated": tag_skipped_repositories > 0,
    }
