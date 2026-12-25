"""File-backed catalog for exported offline image bundles.

The bundle store is the source of truth: an exported bundle is visible only
while its OCI layout, tar archive and sidecar still exist under
``IMAGE_STORE_PATH``.  The hidden ``.mirrorx-image-bundles.json`` file at the
store root records the catalog metadata; the database is not used.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.features.images.bundle_schemas import BUNDLE_NAME_RE

logger = logging.getLogger(__name__)

INDEX_NAME = ".mirrorx-image-bundles.json"
INDEX_SCHEMA = "mirrorx-image-bundles/v1"


def index_path(root: Path) -> Path:
    return root / INDEX_NAME


def _valid_name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or not BUNDLE_NAME_RE.match(name) or ".." in name:
        return None
    return name


def relative_paths(name: str) -> tuple[str, str, str]:
    return f"images/{name}/oci", f"exports/{name}.tar", f"exports/{name}.json"


def _iso(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _files_exist(root: Path, name: str) -> bool:
    """All three managed artifacts must exist as real files below the store."""
    try:
        base = root.resolve()
        oci_rel, tar_rel, sidecar_rel = relative_paths(name)
        oci = (root / oci_rel).resolve()
        tar = (root / tar_rel).resolve()
        sidecar = (root / sidecar_rel).resolve()
        for path in (oci, tar, sidecar):
            if path == base or not path.is_relative_to(base):
                return False
        return (
            oci.is_dir()
            and (oci / "oci-layout").is_file()
            and (oci / "blobs").is_dir()
            and tar.is_file()
            and sidecar.is_file()
        )
    except (OSError, RuntimeError, ValueError):
        return False


def _normalize_platforms(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if isinstance(item, str) and item.strip()]


def _normalize_entry(
    root: Path,
    raw: dict[str, Any],
    *,
    entry_id: int,
    find_task_id: Callable[[str], int | None] | None = None,
    task_exists: Callable[[int], bool] | None = None,
) -> dict[str, Any] | None:
    name = _valid_name(raw.get("bundle_name"))
    if not name or not _files_exist(root, name):
        return None
    oci_rel, tar_rel, sidecar_rel = relative_paths(name)
    _, tar_path, sidecar_path = (
        root / oci_rel,
        root / tar_rel,
        root / sidecar_rel,
    )
    created_at = _iso(raw.get("created_at"))
    if created_at is None:
        try:
            created_at = datetime.fromtimestamp(
                tar_path.stat().st_mtime, tz=timezone.utc
            ).isoformat()
        except OSError:
            return None
    finished_at = _iso(raw.get("finished_at")) or created_at
    task_id: int | None = None
    raw_task_id = raw.get("task_id")
    if isinstance(raw_task_id, int) and raw_task_id > 0:
        if task_exists is None or task_exists(raw_task_id):
            task_id = raw_task_id
    if task_id is None and find_task_id is not None:
        task_id = find_task_id(name)

    try:
        size_bytes = max(0, int(raw.get("size_bytes") or 0))
    except (TypeError, ValueError):
        size_bytes = 0
    try:
        blobs = max(0, int(raw.get("blobs") or 0))
    except (TypeError, ValueError):
        blobs = 0
    manifest_digest = raw.get("manifest_digest")
    tar_sha256 = raw.get("tar_sha256")
    return {
        "id": entry_id,
        "bundle_name": name,
        "source_ref": str(raw.get("source_ref") or ""),
        "manifest_digest": str(manifest_digest) if manifest_digest else None,
        "platforms": _normalize_platforms(raw.get("platforms")),
        "size_bytes": size_bytes,
        "blobs": blobs,
        "state": "exported",
        "oci_path": oci_rel,
        "export_path": tar_rel,
        "sidecar_path": sidecar_rel,
        "tar_sha256": str(tar_sha256) if tar_sha256 else None,
        "task_id": task_id,
        "error": None,
        "created_at": created_at,
        "finished_at": finished_at,
    }


def _discover_from_sidecars(
    root: Path,
    *,
    find_task_id: Callable[[str], int | None] | None = None,
    task_exists: Callable[[int], bool] | None = None,
) -> list[dict[str, Any]]:
    """Bootstrap (or recover) the hidden catalog from existing sidecars."""
    exports = root / "exports"
    if not exports.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    next_id = 1
    for sidecar in sorted(exports.glob("*.json")):
        name = _valid_name(sidecar.stem)
        if not name or not _files_exist(root, name):
            continue
        try:
            raw = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict) or raw.get("schema") != "mirrorx-image-bundle/v1":
            continue
        sidecar_name = raw.get("bundle_name")
        if sidecar_name is not None and sidecar_name != name:
            continue
        source = dict(raw)
        source.setdefault("created_at", None)
        entry = _normalize_entry(
            root,
            source,
            entry_id=next_id,
            find_task_id=find_task_id,
            task_exists=task_exists,
        )
        if entry is None or entry["bundle_name"] in {item["bundle_name"] for item in entries}:
            continue
        while entry["id"] in used_ids:
            next_id += 1
            entry["id"] = next_id
        used_ids.add(entry["id"])
        entries.append(entry)
        next_id += 1
    return entries


def _read_raw(root: Path) -> dict[str, Any] | None:
    path = index_path(root)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("无法读取离线镜像包隐藏索引：%s", path)
        return None
    if (
        not isinstance(data, dict)
        or data.get("schema") != INDEX_SCHEMA
        or not isinstance(data.get("items"), list)
    ):
        return None
    return data


def _write_raw(root: Path, data: dict[str, Any]) -> None:
    path = index_path(root)
    root.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f"{INDEX_NAME}.", suffix=".tmp", dir=str(root)
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except OSError:
        temp_path.unlink(missing_ok=True)
        raise


def load_entries(
    root: Path,
    *,
    find_task_id: Callable[[str], int | None] | None = None,
    task_exists: Callable[[int], bool] | None = None,
    persist_reconciled: bool = True,
) -> list[dict[str, Any]]:
    """Return valid entries; missing files are removed/hidden immediately."""
    raw = _read_raw(root)
    if raw is None:
        entries = _discover_from_sidecars(
            root, find_task_id=find_task_id, task_exists=task_exists
        )
        next_id = max((item["id"] for item in entries), default=0) + 1
        if persist_reconciled and (entries or index_path(root).exists()):
            try:
                _write_raw(
                    root,
                    {"schema": INDEX_SCHEMA, "next_id": next_id, "items": entries},
                )
            except OSError:
                logger.warning("无法写入离线镜像包隐藏索引", exc_info=True)
        return entries

    raw_items = raw.get("items", [])
    entries: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    used_names: set[str] = set()
    changed = False
    for item in raw_items:
        if not isinstance(item, dict):
            changed = True
            continue
        raw_id = item.get("id")
        name = _valid_name(item.get("bundle_name"))
        if not isinstance(raw_id, int) or raw_id <= 0 or not name:
            changed = True
            continue
        if raw_id in used_ids or name in used_names:
            changed = True
            continue
        entry = _normalize_entry(
            root,
            item,
            entry_id=raw_id,
            find_task_id=find_task_id,
            task_exists=task_exists,
        )
        if entry is None:
            changed = True
            continue
        stored_paths = (
            item.get("oci_path"),
            item.get("export_path"),
            item.get("sidecar_path"),
        )
        if stored_paths != relative_paths(name):
            changed = True
        if entry.get("task_id") != item.get("task_id"):
            changed = True
        if item.get("state") != "exported":
            changed = True
        used_ids.add(raw_id)
        used_names.add(name)
        entries.append(entry)

    try:
        raw_next_id = int(raw.get("next_id") or 1)
    except (TypeError, ValueError):
        raw_next_id = 1
    next_id = max(raw_next_id, max(used_ids, default=0) + 1, 1)
    if changed or raw_next_id != next_id:
        if persist_reconciled:
            try:
                _write_raw(
                    root,
                    {"schema": INDEX_SCHEMA, "next_id": next_id, "items": entries},
                )
            except OSError:
                logger.warning("无法更新离线镜像包隐藏索引", exc_info=True)
    return entries


def write_entries(
    root: Path,
    entries: list[dict[str, Any]],
    *,
    next_id: int | None = None,
) -> None:
    assigned = next_id
    if assigned is None:
        assigned = max((item["id"] for item in entries), default=0) + 1
    assigned = max(assigned, max((item["id"] for item in entries), default=0) + 1)
    _write_raw(
        root,
        {"schema": INDEX_SCHEMA, "next_id": assigned, "items": entries},
    )


def upsert_entry(
    root: Path,
    entry: dict[str, Any],
    *,
    find_task_id: Callable[[str], int | None] | None = None,
    task_exists: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Add or update an exported bundle in the hidden catalog."""
    name = _valid_name(entry.get("bundle_name"))
    if not name or not _files_exist(root, name):
        raise ValueError("离线镜像包文件不完整，无法写入隐藏索引。")
    entries = load_entries(
        root, find_task_id=find_task_id, task_exists=task_exists
    )
    existing = next((item for item in entries if item["bundle_name"] == name), None)
    raw_next_id = 1
    raw = _read_raw(root)
    if raw is not None:
        try:
            raw_next_id = int(raw.get("next_id") or 1)
        except (TypeError, ValueError):
            raw_next_id = 1
    entry_id = existing["id"] if existing else max(
        raw_next_id, max((item["id"] for item in entries), default=0) + 1, 1
    )
    normalized = _normalize_entry(
        root,
        entry,
        entry_id=entry_id,
        find_task_id=find_task_id,
        task_exists=task_exists,
    )
    if normalized is None:
        raise ValueError("离线镜像包文件不完整，无法写入隐藏索引。")
    if existing:
        entries = [normalized if item["bundle_name"] == name else item for item in entries]
    else:
        entries.append(normalized)
    entries.sort(key=lambda item: (item.get("created_at") or "", item["id"]), reverse=True)
    write_entries(root, entries, next_id=max(raw_next_id, max((item["id"] for item in entries), default=0) + 1))
    return normalized
