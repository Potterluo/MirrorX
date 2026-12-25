"""Safe, streaming browser downloads for MirrorX artifacts.

Three read-only endpoints serve files that already live inside MirrorX-managed
storage:

* ``GET /api/images/bundles/{bundle_id}/download/tar``      offline bundle tar
* ``GET /api/images/bundles/{bundle_id}/download/sidecar``  bundle sidecar JSON
* ``GET /api/models/{model_id}/files/{file_path:path}``     one model file

The frontend links to these URLs directly (``<a href>`` / navigation), so the
responses are Starlette ``FileResponse`` attachments: async chunked streaming,
``Content-Length``, UTF-8-safe ``Content-Disposition`` and built-in Range
support. Nothing is read into memory here.

Security model
--------------
* Bundle files are only served for rows in state ``exported``. The recorded
  ``export_path`` / ``sidecar_path`` is resolved (symlinks followed) and must
  stay inside ``IMAGE_STORE_PATH``; a poisoned row cannot read sibling files.
* Model files are resolved inside the catalogued model directory under
  ``MODEL_ROOT``. Only regular files are served. Absolute paths, drive/UNC
  paths, ``..``/``.`` segments, backslashes, control characters, hidden files
  and MirrorX metadata (``.mirrorx.json``, ``.mirrorx-integrity.json``, ...)
  are rejected before touching the filesystem. After symlink resolution the
  target must still be inside the model directory, so links escaping the
  directory (file or directory links) are refused as well.
* Request paths, tokens and file contents are never logged.
"""
from __future__ import annotations

import logging
import mimetypes
import os
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from starlette.responses import FileResponse

from app.config import settings
from app.database import get_db
from app.features.images import bundle_service
from app.features.models import service as model_service
from app.features.models.orm import ImageBundle

logger = logging.getLogger(__name__)

router = APIRouter(tags=["artifacts"])

# Defence in depth for direct navigations: the payload must never be treated as
# an active document even when a model repository happens to contain .html/.svg.
_DOWNLOAD_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, no-store",
}

_MAX_FILE_PATH_LENGTH = 4096

# DOS device names are still special on Windows even with an extension
# ("NUL.txt"); never hand them to the filesystem layer.
_WINDOWS_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


# ── Shared helpers ─────────────────────────────────────────────


def _regular_file_info(path: Path) -> os.stat_result | None:
    """Return stat info when *path* is an existing regular file, else None."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return info


def _download_response(path: Path, *, filename: str, media_type: str) -> FileResponse:
    """Build the attachment response; Starlette streams it asynchronously."""
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        content_disposition_type="attachment",
        headers=dict(_DOWNLOAD_HEADERS),
    )


# ── Offline image bundles ──────────────────────────────────────


def _bundle_download_filename(row: ImageBundle, suffix: str) -> str:
    """Return ``<bundle_name><suffix>`` with header/path-unsafe chars replaced.

    Valid bundle names (ASCII letters, digits, ``_ . -``) pass through
    unchanged. Non-ASCII names are passed to Starlette as-is and encoded as
    RFC 5987 ``filename*=utf-8''...`` in Content-Disposition.
    """
    raw = str(row.bundle_name or "").strip()
    cleaned = "".join(
        "_" if (ch in "/\\" or ord(ch) < 32 or ord(ch) == 127) else ch for ch in raw
    )
    cleaned = cleaned.strip().strip(".").strip()
    cleaned = cleaned[:180].rstrip(" .")
    if not cleaned:
        cleaned = f"image-bundle-{row.id}"
    return f"{cleaned}{suffix}"


def _locate_bundle_file(row: ImageBundle, kind: str) -> tuple[Path, str, str]:
    """Validate state + recorded path; return (path, filename, media_type)."""
    if row.state == "exporting":
        raise HTTPException(status_code=409, detail="离线镜像包仍在导出中，暂不可下载，请等待导出完成。")
    if row.state == "failed":
        raise HTTPException(status_code=409, detail="离线镜像包导出失败，无法下载，请重新导出。")
    if row.state != "exported":
        raise HTTPException(status_code=409, detail="离线镜像包当前状态不可下载。")

    try:
        root = bundle_service.store_root().resolve()
    except bundle_service.ImageError as exc:
        # IMAGE_STORE_PATH 未配置 → 503 with the service's clear detail.
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="离线镜像包存储目录不可用，无法下载。") from exc

    if kind == "tar":
        raw_path = row.export_path
        suffix, media_type, label = ".tar", "application/x-tar", "tar 包"
    else:
        raw_path = row.sidecar_path
        suffix, media_type, label = ".json", "application/json", "sidecar 清单"

    if not raw_path or not str(raw_path).strip():
        raise HTTPException(status_code=404, detail=f"离线镜像包缺少 {label} 文件记录，无法下载。")

    try:
        candidate = Path(str(raw_path)).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        logger.warning("Refusing image bundle %s download (%s): recorded path is not resolvable", row.id, kind)
        raise HTTPException(status_code=403, detail=f"离线镜像包 {label} 文件路径不合法，拒绝下载。") from exc

    if candidate == root or not candidate.is_relative_to(root):
        logger.warning(
            "Refusing image bundle %s download (%s): recorded path is outside the managed store root",
            row.id,
            kind,
        )
        raise HTTPException(status_code=403, detail=f"离线镜像包 {label} 文件不在受管存储目录内，拒绝下载。")

    if _regular_file_info(candidate) is None:
        raise HTTPException(
            status_code=404,
            detail=f"离线镜像包 {label} 文件不存在或不是普通文件，可能已被清理，请重新导出。",
        )

    return candidate, _bundle_download_filename(row, suffix), media_type


def _get_bundle_or_404(db: Session, bundle_id: int) -> ImageBundle:
    row = db.get(ImageBundle, bundle_id)
    if row is None:
        raise HTTPException(status_code=404, detail="离线镜像包不存在。")
    return row


@router.get("/images/bundles/{bundle_id}/download/tar")
def download_bundle_tar(bundle_id: int, db: Session = Depends(get_db)):
    """Download the original offline bundle tar as an attachment."""
    row = _get_bundle_or_404(db, bundle_id)
    path, filename, media_type = _locate_bundle_file(row, "tar")
    return _download_response(path, filename=filename, media_type=media_type)


@router.get("/images/bundles/{bundle_id}/download/sidecar")
def download_bundle_sidecar(bundle_id: int, db: Session = Depends(get_db)):
    """Download the original bundle sidecar JSON as an attachment."""
    row = _get_bundle_or_404(db, bundle_id)
    path, filename, media_type = _locate_bundle_file(row, "sidecar")
    return _download_response(path, filename=filename, media_type=media_type)


# ── Local model files ──────────────────────────────────────────


def _resolve_model_root() -> Path:
    raw = (settings.MODEL_ROOT or "").strip()
    if not raw:
        raise HTTPException(status_code=503, detail="模型库目录（MODEL_ROOT）未配置，无法下载模型文件。")
    try:
        root = Path(raw).expanduser()
        if not root.is_absolute():
            root = Path.cwd() / root
        root = root.resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="模型库目录配置无效，无法下载模型文件。") from exc
    try:
        if not root.is_dir():
            raise HTTPException(status_code=503, detail="模型库目录不存在或尚未挂载，无法下载模型文件。")
        with os.scandir(root) as iterator:
            next(iterator, None)
    except HTTPException:
        raise
    except OSError as exc:
        raise HTTPException(status_code=503, detail="模型库目录不可读，无法下载模型文件。") from exc
    return root


def _model_directory(root: Path, row) -> Path:
    """Resolve the catalogued model directory strictly below MODEL_ROOT."""
    dir_name = str(row.dir_name or "")
    if (
        not dir_name
        or dir_name in {".", ".."}
        or dir_name.startswith(".")
        or "/" in dir_name
        or "\\" in dir_name
        or ":" in dir_name
        or "\x00" in dir_name
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in dir_name)
    ):
        raise HTTPException(status_code=404, detail="模型资产不存在，可能尚未完成扫描。")
    try:
        model_dir = (root / dir_name).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="模型目录不存在或不可访问，请刷新模型索引后重试。") from exc
    if model_dir == root or not model_dir.is_relative_to(root):
        # A model directory that is a symlink escaping MODEL_ROOT must not be served.
        logger.warning("Refusing model asset %s: directory resolves outside MODEL_ROOT", getattr(row, "id", "?"))
        raise HTTPException(status_code=403, detail="模型目录不在模型库根目录内，拒绝下载。")
    try:
        relative_dir = model_dir.relative_to(root)
    except ValueError as exc:  # pragma: no cover - guarded by is_relative_to above
        raise HTTPException(status_code=403, detail="模型目录不在模型库根目录内，拒绝下载。") from exc
    if any(part.startswith(".") for part in relative_dir.parts):
        # Hidden directories are never part of the catalog (also blocks 8.3/alias
        # names that resolve to a hidden directory).
        raise HTTPException(status_code=404, detail="模型资产不存在，可能尚未完成扫描。")
    if not model_dir.is_dir():
        raise HTTPException(status_code=404, detail="模型目录不存在，请刷新模型索引后重试。")
    return model_dir


def _split_model_file_path(file_path: str) -> list[str]:
    """Validate the requested relative path and return its segments.

    Everything here is pure string validation, performed before any filesystem
    access. All dot-prefixed names are rejected: the catalog never lists hidden
    entries, and this also covers MirrorX's managed metadata files
    (``.mirrorx.json``, ``.mirrorx-integrity.json`` and their temp variants).
    """
    raw = file_path or ""
    if not raw or len(raw) > _MAX_FILE_PATH_LENGTH:
        raise HTTPException(status_code=403, detail="模型文件路径不合法，拒绝访问。")
    # Control characters (including NUL) and backslashes could smuggle a second
    # path dialect past validation; ':' covers drive letters and NTFS streams.
    if "\\" in raw or ":" in raw or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise HTTPException(status_code=403, detail="模型文件路径不合法，拒绝访问。")
    if raw.startswith("/") or PurePosixPath(raw).is_absolute() or PureWindowsPath(raw).drive:
        raise HTTPException(status_code=403, detail="模型文件路径必须为相对路径，拒绝访问。")

    parts = raw.split("/")
    for part in parts:
        if part in {"", ".", ".."}:
            raise HTTPException(status_code=403, detail="模型文件路径包含非法路径段，拒绝访问。")
        if part.startswith("."):
            # Hidden files/directories and MirrorX management metadata.
            raise HTTPException(status_code=403, detail="模型隐藏文件或受管元文件不提供下载，拒绝访问。")
        if part.rstrip(" .") != part:
            # Windows silently strips trailing dots/spaces, which could alias
            # a hidden management file or another name.
            raise HTTPException(status_code=403, detail="模型文件路径包含非法文件名，拒绝访问。")
        if part.split(".", 1)[0].casefold() in _WINDOWS_RESERVED_NAMES:
            raise HTTPException(status_code=403, detail="模型文件路径包含非法文件名，拒绝访问。")
    return parts


def _resolve_model_file(model_dir: Path, parts: list[str]) -> Path:
    """Resolve one model file; reject escapes, links leaving the dir, dirs."""
    try:
        # strict=True: a missing file or dangling link raises FileNotFoundError.
        # resolve() follows symlinks/junctions, so the containment check below
        # applies to the real target (for file links and directory links alike).
        candidate = model_dir.joinpath(*parts).resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="模型文件不存在或不可访问。") from exc

    if candidate == model_dir or not candidate.is_relative_to(model_dir):
        logger.warning("Refusing model file download: target resolves outside the model directory")
        raise HTTPException(status_code=403, detail="拒绝访问模型目录之外的文件。")

    # Re-check the *resolved* location: a symlink inside the model directory or
    # a Windows 8.3/alias name must not expose hidden management metadata
    # (".mirrorx.json", ".mirrorx-integrity.json", ...) that the catalog hides.
    try:
        resolved_parts = candidate.relative_to(model_dir).parts
    except ValueError as exc:  # pragma: no cover - guarded by is_relative_to above
        raise HTTPException(status_code=403, detail="拒绝访问模型目录之外的文件。") from exc
    if any(part.startswith(".") for part in resolved_parts):
        raise HTTPException(status_code=403, detail="模型隐藏文件或受管元文件不提供下载，拒绝访问。")

    try:
        info = os.stat(candidate)
    except OSError as exc:
        raise HTTPException(status_code=404, detail="模型文件不存在或不可访问。") from exc
    if stat.S_ISDIR(info.st_mode):
        raise HTTPException(status_code=404, detail="请求的是目录，仅支持下载模型目录内的普通文件。")
    if not stat.S_ISREG(info.st_mode):
        raise HTTPException(status_code=404, detail="仅支持下载模型目录内的普通文件。")
    return candidate


def _lookup_model(db: Session, model_id: str):
    """Find the catalogued model row the same way the model detail API does."""
    # Like GET /api/models/{model_id}: lazily build the index on first access.
    model_service.ensure_index(db)
    row = model_service.find_row(db, model_id)
    if row is None:
        raise HTTPException(status_code=404, detail="模型资产不存在，可能尚未完成扫描。")
    return row


@router.get("/models/{model_id}/files/{file_path:path}")
def download_model_file(model_id: str, file_path: str, db: Session = Depends(get_db)):
    """Download one regular file from a local model directory as an attachment."""
    root = _resolve_model_root()
    parts = _split_model_file_path(file_path)
    row = _lookup_model(db, model_id)
    model_dir = _model_directory(root, row)
    candidate = _resolve_model_file(model_dir, parts)

    filename = parts[-1]
    media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return _download_response(candidate, filename=filename, media_type=media_type)
