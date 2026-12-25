"""REST API for the model artifact domain."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.pagination import PaginationQuery
from app.features.models import service as svc
from app.features.models.discovery import DiscoveryError
from app.features.models.schemas import ModelBindRequest, ModelDownloadRequest, ModelVerifyRequest
from app.features.tasks.schemas import TaskResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/models", tags=["models"])


def _raise_model_error(exc: svc.ModelError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("")
def list_models(
    pagination: PaginationQuery,
    q: str = Query("", max_length=100),
    kind: str = Query("", max_length=32),
    family: str = Query("", max_length=100),
    format: str = Query("", max_length=100),
    status: str = Query("", max_length=32),
    sort: str = Query("modified", max_length=20),
    order: str = Query("desc", max_length=8),
    db: Session = Depends(get_db),
):
    return svc.list_models(
        db,
        q=q,
        kind=kind,
        family=family,
        fmt=format,
        status=status,
        sort=sort,
        order=order,
        page=pagination.page,
        page_size=pagination.page_size,
        offset=pagination.offset,
    )


@router.post("/refresh")
def refresh_models(db: Session = Depends(get_db)):
    return svc.refresh_models(db)


@router.get("/discovery/leaderboard")
def discovery_leaderboard(
    provider: str = Query(...),
    limit: int = Query(10, ge=1, le=30),
    refresh: bool = Query(False),
):
    if provider not in ("huggingface", "modelscope"):
        raise HTTPException(status_code=422, detail="provider 必须是 huggingface 或 modelscope。")
    try:
        return svc.discovery_leaderboard(provider=provider, limit=limit, refresh=refresh)
    except DiscoveryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/discovery/search")
def discovery_search(
    q: str = Query("", max_length=100),
    provider: str = Query("all"),
    sort: str = Query("downloads"),
    limit: int = Query(12, ge=1, le=24),
    refresh: bool = Query(False),
):
    if provider not in ("all", "huggingface", "modelscope"):
        raise HTTPException(status_code=422, detail="provider 参数不合法。")
    if sort not in ("downloads", "likes", "updated"):
        sort = "downloads"
    try:
        return svc.discovery_search(query=q, provider=provider, sort=sort, limit=limit, refresh=refresh)
    except DiscoveryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/download", response_model=TaskResponse, status_code=201)
def download_model(payload: ModelDownloadRequest, db: Session = Depends(get_db)):
    try:
        return svc._task_brief(svc.create_download_task(db, payload))
    except svc.ModelError as exc:
        _raise_model_error(exc)


@router.get("/{model_id}")
def get_model(model_id: str, db: Session = Depends(get_db)):
    data = svc.get_model_detail(db, model_id)
    if data is None:
        raise HTTPException(status_code=404, detail="模型资产不存在，可能尚未完成扫描。")
    return data


@router.get("/{model_id}/integrity")
def get_integrity(model_id: str, db: Session = Depends(get_db)):
    data = svc.get_integrity_status(db, model_id)
    if data is None:
        raise HTTPException(status_code=404, detail="模型资产不存在，可能尚未完成扫描。")
    return data


@router.post("/{model_id}/integrity/bind")
def bind_integrity(model_id: str, payload: ModelBindRequest, db: Session = Depends(get_db)):
    try:
        return svc.bind_model(db, model_id, payload)
    except svc.ModelError as exc:
        _raise_model_error(exc)


@router.post("/{model_id}/integrity/verify", response_model=TaskResponse, status_code=202)
def verify_integrity(model_id: str, payload: ModelVerifyRequest | None = None, db: Session = Depends(get_db)):
    try:
        return svc._task_brief(svc.create_verify_task(db, model_id, payload))
    except svc.ModelError as exc:
        _raise_model_error(exc)
