"""Model artifact catalog, binding and task creation service."""
from __future__ import annotations

import json
import logging
import os
import stat
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.features.models import integrity
from app.features.models import tokens
from app.features.models.catalog import RootConfig, scan_model_dir, scan_root, size_bucket, utc_now
from app.features.models.discovery import DiscoveryService
from app.features.models.orm import ModelAsset
from app.features.models.schemas import DIR_RE, RESERVED_DIRS, ModelBindRequest, ModelDownloadRequest, ModelVerifyRequest
from app.features.models.settings_adapter import model_settings
from app.features.tasks.models import SyncTask

logger = logging.getLogger(__name__)

_integrity = integrity.IntegrityService(model_settings)
_discovery = DiscoveryService(model_settings)
DEFAULT_ROOT = RootConfig(id="public", label="模型库", path="/mnt/model")


class ModelError(Exception):
    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _json(value: Any, default: Any) -> Any:
    try:
        parsed = json.loads(value) if value else default
        return parsed if isinstance(parsed, type(default)) else default
    except (TypeError, ValueError):
        return default


def _root() -> RootConfig:
    return RootConfig(
        id="public",
        label="模型库",
        path=settings.MODEL_ROOT or "",
        description="模型目录 · 文件系统优先索引",
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def model_id_for(row: ModelAsset) -> str:
    return f"{row.root_id}:{row.dir_name}"


def find_row(db: Session, model_id: str) -> ModelAsset | None:
    raw = str(model_id or "").strip()
    if ":" in raw:
        root_id, dir_name = raw.split(":", 1)
    else:
        root_id, dir_name = "public", raw
    if not dir_name or "/" in dir_name or "\\" in dir_name or dir_name in {".", ".."}:
        return None
    return db.query(ModelAsset).filter(ModelAsset.root_id == root_id, ModelAsset.dir_name == dir_name).first()


def _manifest_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    summary = integrity.summarize_manifest(manifest)
    return {
        "provider": summary.get("provider"),
        "repo_id": summary.get("repo_id"),
        "revision": summary.get("revision"),
        "commit": summary.get("commit"),
        "generated_at": summary.get("generated_at"),
        "source": summary.get("source"),
        "file_count": summary.get("file_count"),
        "total_bytes": summary.get("total_bytes"),
        "allow_patterns": summary.get("allow_patterns") or [],
        "ignore_patterns": summary.get("ignore_patterns") or [],
        "manifest_file": summary.get("manifest_file") or integrity.MANIFEST_NAME,
        "last_check": summary.get("last_check"),
    }


def _apply_manifest(row: ModelAsset, manifest: dict[str, Any] | None) -> None:
    if not manifest:
        row.manifest_provider = None
        row.manifest_repo = None
        row.manifest_revision = None
        row.manifest_commit = None
        row.manifest_generated_at = None
        row.manifest_file_count = None
        row.manifest_total_bytes = None
        row.manifest_source = None
        row.integrity_status = None
        row.last_checked_at = None
        row.integrity_counts_json = None
        row.last_check_json = None
        return
    row.manifest_provider = manifest.get("provider")
    row.manifest_repo = manifest.get("repo_id")
    row.manifest_revision = manifest.get("revision")
    row.manifest_commit = manifest.get("commit")
    row.manifest_generated_at = manifest.get("generated_at")
    row.manifest_file_count = manifest.get("file_count")
    row.manifest_total_bytes = manifest.get("total_bytes")
    row.manifest_source = manifest.get("source")
    last = manifest.get("last_check") or None
    row.integrity_status = (last or {}).get("status")
    row.last_checked_at = (last or {}).get("checked_at")
    row.integrity_counts_json = json.dumps((last or {}).get("counts") or {}, ensure_ascii=False) if last else None
    row.last_check_json = json.dumps(last, ensure_ascii=False) if last else None


def _upsert_record(db: Session, record: dict[str, Any]) -> ModelAsset:
    root_id = record.get("root") or "public"
    dir_name = record["name"]
    row = db.query(ModelAsset).filter(ModelAsset.root_id == root_id, ModelAsset.dir_name == dir_name).first()
    if row is None:
        row = ModelAsset(root_id=root_id, dir_name=dir_name)
        db.add(row)
    row.path = record["path"]
    row.name = record["name"]
    row.kind = record["kind"]
    row.kind_label = record.get("kind_label")
    row.family = record.get("family")
    row.formats_json = json.dumps(record.get("formats") or [], ensure_ascii=False)
    row.capabilities_json = json.dumps(record.get("capabilities") or [], ensure_ascii=False)
    row.size_bytes = int(record.get("size_bytes") or 0)
    row.file_count = int(record.get("file_count") or 0)
    row.modified_at = record.get("modified_at")
    row.metadata_json = json.dumps(record.get("metadata") or {}, ensure_ascii=False)
    row.files_json = json.dumps(record.get("files") or [], ensure_ascii=False)
    row.top_dirs_json = json.dumps(record.get("top_dirs") or [], ensure_ascii=False)
    row.files_truncated = 1 if record.get("files_truncated") else 0
    row.indexed_at = _now()
    manifest = integrity.read_manifest(record["path"])
    _apply_manifest(row, manifest)
    return row


def refresh_models(db: Session, *, root: RootConfig | None = None) -> dict[str, Any]:
    root = root or _root()
    if not root.path:
        return {"available": False, "root_path": "", "count": 0, "error": "MODEL_ROOT 未配置", "refreshed_at": utc_now()}
    info, records = scan_root(root)
    names = {record["name"] for record in records}
    if not info.get("available"):
        db.query(ModelAsset).filter(ModelAsset.root_id == root.id).delete(synchronize_session=False)
        db.commit()
        return {"available": False, "root_path": os.path.abspath(root.path), "count": 0, "error": info.get("error"), "refreshed_at": utc_now()}
    for record in records:
        _upsert_record(db, record)
    if names:
        db.query(ModelAsset).filter(ModelAsset.root_id == root.id, ~ModelAsset.dir_name.in_(names)).delete(synchronize_session=False)
    else:
        db.query(ModelAsset).filter(ModelAsset.root_id == root.id).delete(synchronize_session=False)
    db.commit()
    return {
        "available": True,
        "root_path": info.get("path") or os.path.abspath(root.path),
        "writable": bool(info.get("writable")),
        "count": len(records),
        "model_count": int(info.get("model_count") or 0),
        "bytes": int(info.get("bytes") or 0),
        "disk_total_bytes": info.get("disk_total_bytes"),
        "disk_free_bytes": info.get("disk_free_bytes"),
        "refreshed_at": utc_now(),
    }


def ensure_index(db: Session) -> None:
    if not settings.MODEL_ROOT:
        return
    if db.query(ModelAsset).count() == 0:
        refresh_models(db)


def refresh_one(db: Session, dir_name: str) -> ModelAsset | None:
    if not isinstance(dir_name, str) or not DIR_RE.match(dir_name) or dir_name.startswith(".") or dir_name.lower() in RESERVED_DIRS:
        return None
    root = _root()
    path = os.path.join(os.path.abspath(root.path), dir_name)
    if not root.path or not os.path.isdir(path) or os.path.islink(path):
        return None
    record = scan_model_dir(root, dir_name, path)
    row = _upsert_record(db, record)
    db.commit()
    db.refresh(row)
    return row


def _active_verify_ids(db: Session) -> set[str]:
    result: set[str] = set()
    rows = db.query(SyncTask).filter(SyncTask.kind == "model_verify", SyncTask.last_status.in_(["queued", "running"])).all()
    for task in rows:
        try:
            spec = json.loads(task.spec_json or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(spec, dict) and spec.get("model_id"):
            result.add(str(spec["model_id"]))
    return result


def _status_for(row: ModelAsset, active_verify: set[str] | None = None) -> str:
    if active_verify and model_id_for(row) in active_verify:
        return "verifying"
    if not row.manifest_provider:
        return "unbound"
    if not row.integrity_status:
        return "pending"
    return row.integrity_status


def row_to_dict(row: ModelAsset, *, detail: bool = False, active_verify: set[str] | None = None) -> dict[str, Any]:
    manifest = None
    if row.manifest_provider:
        manifest = {
            "provider": row.manifest_provider,
            "repo_id": row.manifest_repo,
            "revision": row.manifest_revision,
            "commit": row.manifest_commit,
            "generated_at": row.manifest_generated_at,
            "source": row.manifest_source,
            "file_count": row.manifest_file_count,
            "total_bytes": row.manifest_total_bytes,
            "manifest_file": integrity.MANIFEST_NAME,
        }
    last_check = _json(row.last_check_json, {}) if row.last_check_json else None
    data: dict[str, Any] = {
        "id": model_id_for(row),
        "name": row.name,
        "root": row.root_id,
        "root_id": row.root_id,
        "root_label": _root().label if row.root_id == "public" else row.root_id,
        "path": row.path,
        "kind": row.kind,
        "kind_label": row.kind_label or row.kind,
        "family": row.family or "其他",
        "formats": _json(row.formats_json, []),
        "capabilities": _json(row.capabilities_json, []),
        "size_bytes": int(row.size_bytes or 0),
        "size_bucket": size_bucket(int(row.size_bytes or 0)),
        "file_count": int(row.file_count or 0),
        "modified_at": row.modified_at,
        "metadata": _json(row.metadata_json, {}),
        "top_dirs": _json(row.top_dirs_json, []),
        "manifest": manifest,
        "last_check": last_check,
        "bound": manifest is not None,
        "status": _status_for(row, active_verify),
    }
    if detail:
        data["files"] = _json(row.files_json, [])
        data["files_truncated"] = bool(row.files_truncated)
    return data


def _filter_status(row: ModelAsset, active_verify: set[str], wanted: str | None) -> bool:
    if not wanted:
        return True
    return _status_for(row, active_verify) == wanted


def list_models(
    db: Session,
    *,
    q: str = "",
    kind: str = "",
    family: str = "",
    fmt: str = "",
    status: str = "",
    sort: str = "modified",
    order: str = "desc",
    page: int = 1,
    page_size: int = 50,
    offset: int | None = None,
) -> dict[str, Any]:
    ensure_index(db)
    rows = db.query(ModelAsset).all()
    active = _active_verify_ids(db)
    needle = (q or "").strip().lower()
    filtered: list[ModelAsset] = []
    for row in rows:
        if kind and row.kind != kind:
            continue
        if family and (row.family or "其他") != family:
            continue
        if fmt and fmt not in _json(row.formats_json, []):
            continue
        if not _filter_status(row, active, status):
            continue
        if needle:
            haystack = " ".join([row.name or "", row.dir_name or "", row.family or "", row.kind_label or "", row.manifest_repo or "", " ".join(_json(row.formats_json, []))]).lower()
            if needle not in haystack:
                continue
        filtered.append(row)

    reverse = (order or "desc").lower() != "asc"
    if sort == "name":
        filtered.sort(key=lambda r: (r.name or "").casefold(), reverse=reverse)
    elif sort == "size":
        filtered.sort(key=lambda r: int(r.size_bytes or 0), reverse=reverse)
    elif sort == "files":
        filtered.sort(key=lambda r: int(r.file_count or 0), reverse=reverse)
    else:
        filtered.sort(key=lambda r: r.modified_at or "", reverse=reverse)
    total = len(filtered)
    page_size = max(1, int(page_size))
    start = max(0, int(offset)) if offset is not None else max(0, (max(1, page) - 1) * page_size)
    page = start // page_size + 1
    items = [row_to_dict(row, active_verify=active) for row in filtered[start : start + page_size]]
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
        "facets": {
            "families": sorted({r.family or "其他" for r in rows}),
            "formats": sorted({f for r in rows for f in _json(r.formats_json, [])}),
            "kinds": sorted({r.kind for r in rows}),
            "statuses": sorted({_status_for(r, active) for r in rows}),
        },
        "stats": {
            "models": len(rows),
            "size_bytes": sum(int(r.size_bytes or 0) for r in rows),
            "bound": sum(1 for r in rows if r.manifest_provider),
            "status_counts": {
                key: sum(1 for r in rows if _status_for(r, active) == key)
                for key in ("unbound", "pending", "verifying", "consistent", "upstream_changed", "mismatch")
            },
        },
        "root": {
            "available": bool(settings.MODEL_ROOT and os.path.isdir(settings.MODEL_ROOT)),
            "path": os.path.abspath(settings.MODEL_ROOT) if settings.MODEL_ROOT else "",
            "read_only": not bool(settings.MODEL_ROOT and os.path.isdir(settings.MODEL_ROOT) and os.access(settings.MODEL_ROOT, os.W_OK | os.X_OK)),
        },
    }


def get_model_detail(db: Session, model_id: str) -> dict[str, Any] | None:
    ensure_index(db)
    row = find_row(db, model_id)
    if row is None:
        return None
    active = _active_verify_ids(db)
    return row_to_dict(row, detail=True, active_verify=active)


def get_integrity_status(db: Session, model_id: str) -> dict[str, Any] | None:
    row = find_row(db, model_id)
    if row is None:
        return None
    manifest = integrity.read_manifest(row.path) if os.path.isdir(row.path) else None
    active_task = None
    for task in db.query(SyncTask).filter(SyncTask.kind == "model_verify", SyncTask.last_status.in_(["queued", "running"])).order_by(SyncTask.created_at.desc()).all():
        try:
            spec = json.loads(task.spec_json or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(spec, dict) and spec.get("model_id") == model_id:
            active_task = task
            break
    if manifest is None:
        return {"model_id": model_id, "bound": False, "manifest": None, "last_check": None, "active_task": None}
    summary = _manifest_summary(manifest)
    return {
        "model_id": model_id,
        "bound": True,
        "manifest": summary,
        "last_check": manifest.get("last_check"),
        "active_task": (
            {"id": active_task.id, "status": active_task.last_status, "progress_current": active_task.progress_current, "progress_total": active_task.progress_total}
            if active_task
            else None
        ),
    }


def _task_brief(task: SyncTask) -> dict[str, Any]:
    from app.features.tasks.schemas import TaskResponse

    return TaskResponse.model_validate(task).model_dump()


def _find_active_task_for_model(db: Session, model_id: str, kind: str) -> SyncTask | None:
    for task in db.query(SyncTask).filter(SyncTask.kind == kind, SyncTask.last_status.in_(["queued", "running"])).all():
        try:
            spec = json.loads(task.spec_json or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(spec, dict) and spec.get("model_id") == model_id:
            return task
    return None


def create_download_task(db: Session, payload: ModelDownloadRequest) -> SyncTask:
    if not settings.MODEL_ROOT or not os.path.isdir(settings.MODEL_ROOT):
        raise ModelError("模型库未配置或挂载不可用，无法创建模型下载任务。", 503)
    root_path = os.path.abspath(settings.MODEL_ROOT)
    dir_name = payload.dir_name or payload.repo_id.split("/")[-1]
    if not DIR_RE.match(dir_name) or dir_name.startswith(".") or dir_name.lower() in RESERVED_DIRS:
        raise ModelError("目录名只能包含字母、数字、点、下划线和短横线，且不能以点开头。", 422)
    target = os.path.join(root_path, dir_name)
    if os.path.islink(target) or (os.path.exists(target) and not os.path.isdir(target)):
        raise ModelError("目标路径已存在且不是可续写的受管目录。", 409)
    if os.path.isdir(target) and not os.path.isfile(os.path.join(target, ".mirrorx.json")):
        raise ModelError("目标目录已存在且不是模型库受管下载目录，拒绝覆盖已有模型。", 409)
    for task in db.query(SyncTask).filter(SyncTask.kind == "model_pull", SyncTask.last_status.in_(["queued", "running"])).all():
        if task.target_image == target:
            raise ModelError(f"目标目录已有进行中的模型下载任务 #{task.id}。", 409)
    revision = payload.revision or ("main" if payload.provider == "huggingface" else "master")
    spec = {
        "provider": payload.provider,
        "repo_id": payload.repo_id,
        "revision": revision,
        "dir_name": dir_name,
        "allow_patterns": payload.allow_patterns,
        "ignore_patterns": payload.ignore_patterns,
    }
    task = SyncTask(
        source_image=payload.repo_id,
        target_image=target,
        schedule="",
        task_type="once",
        status="active",
        last_status="queued",
        src_tls_verify=True,
        dest_tls_verify=True,
        kind="model_pull",
        spec_json=json.dumps(spec, ensure_ascii=False),
        phase="queued",
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    tokens.put(task.id, payload.token)
    return task


def create_verify_task(db: Session, model_id: str, payload: ModelVerifyRequest | None = None) -> SyncTask:
    row = find_row(db, model_id)
    if row is None:
        raise ModelError("模型资产不存在，可能尚未完成扫描。", 404)
    manifest = integrity.read_manifest(row.path) if os.path.isdir(row.path) else None
    if manifest is None:
        raise ModelError("该模型尚未绑定上游，请先绑定并写入隐藏校验清单。", 409)
    existing = _find_active_task_for_model(db, model_id, "model_verify")
    if existing is not None:
        raise ModelError(f"该模型已有校验任务 #{existing.id} 在排队或执行中。", 409)
    task = SyncTask(
        source_image=manifest.get("repo_id") or row.manifest_repo or row.name,
        target_image="上游一致性校验",
        schedule="",
        task_type="once",
        status="active",
        last_status="queued",
        src_tls_verify=True,
        dest_tls_verify=True,
        kind="model_verify",
        spec_json=json.dumps({"model_id": model_id}, ensure_ascii=False),
        phase="queued",
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    tokens.put(task.id, payload.token if payload else None)
    return task


def bind_model(db: Session, model_id: str, payload: ModelBindRequest) -> dict[str, Any]:
    row = find_row(db, model_id)
    if row is None:
        raise ModelError("模型资产不存在，可能尚未完成扫描。", 404)
    target = row.path
    if not os.path.isdir(target):
        raise ModelError("模型目录不存在，请刷新索引后重试。", 404)
    try:
        manifest = _integrity.bind_model(
            target,
            provider=payload.provider,
            repo_id=payload.repo_id,
            revision=payload.revision,
            token=payload.token,
            allow_patterns=payload.allow_patterns,
            ignore_patterns=payload.ignore_patterns,
            source="bind",
        )
    except integrity.IntegrityError as exc:
        raise ModelError(exc.detail, exc.status_code) from exc
    _apply_manifest(row, manifest)
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return get_integrity_status(db, model_id) or {"model_id": model_id, "bound": True, "manifest": _manifest_summary(manifest), "last_check": None, "active_task": None}


# ---------- discovery (public proxies; no tokens) ----------

def discovery_leaderboard(provider: str, limit: int = 10, refresh: bool = False) -> dict[str, Any]:
    return _discovery.leaderboard(provider=provider, limit=limit, refresh=refresh)


def discovery_search(query: str, provider: str = "all", sort: str = "downloads", limit: int = 12, refresh: bool = False) -> dict[str, Any]:
    return _discovery.search(query=query, provider=provider, sort=sort, limit=limit, refresh=refresh)


def get_integrity_service() -> integrity.IntegrityService:
    return _integrity
