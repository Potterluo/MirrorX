"""REST API for offline image export and read-only registry browsing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.images import bundle_service as svc
from app.features.images.bundle_schemas import ImageExportRequest

router = APIRouter(tags=["image-bundles"])


def _raise(exc: svc.ImageError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/images/bundles")
def list_bundles(q: str = Query("", max_length=100), db: Session = Depends(get_db)):
    return svc.list_bundles(db, q=q)


@router.get("/images/bundles/{bundle_id}")
def get_bundle(bundle_id: int, db: Session = Depends(get_db)):
    item = svc.get_bundle(db, bundle_id)
    if item is None:
        raise HTTPException(status_code=404, detail="离线镜像包不存在。")
    return item


@router.delete("/images/bundles/{bundle_id}")
def delete_bundle(bundle_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_bundle(db, bundle_id)
        return {"ok": True}
    except svc.ImageError as exc:
        _raise(exc)


@router.post("/images/bundles/export", status_code=201)
def export_bundle(payload: ImageExportRequest, db: Session = Depends(get_db)):
    try:
        return svc.create_export_task(db, payload)
    except svc.ImageError as exc:
        _raise(exc)


@router.get("/registries")
def list_registries(db: Session = Depends(get_db)):
    return svc.list_registries(db)


@router.get("/registries/{registry:path}/images")
def list_registry_images(registry: str, q: str = Query("", max_length=100), db: Session = Depends(get_db)):
    return svc.list_registry_images(db, registry=registry, q=q)


@router.post("/registries/refresh")
async def refresh_registries(registry: str = Query("", max_length=200), db: Session = Depends(get_db)):
    return await svc.refresh_registry_cache(db, registry=registry)
