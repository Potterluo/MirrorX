"""REST API for offline image export and read-only registry browsing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.images import bundle_operations as bundle_ops
from app.features.images import bundle_service as svc
from app.features.images.bundle_schemas import ImageExportRequest
from app.pagination import PaginationQuery

router = APIRouter(tags=["image-bundles"])


def _raise(exc: svc.ImageError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/images/bundles")
def list_bundles(q: str = Query("", max_length=100), db: Session = Depends(get_db)):
    return svc.list_bundles(db, q=q)


@router.get("/images/bundle-platforms")
async def get_bundle_platforms(
    image: str = Query(..., min_length=1, max_length=1000, description="Docker image reference including tag"),
    tls_verify: bool = Query(True, description="Verify registry TLS certificates"),
):
    """Probe the image manifest list and return selectable platforms for export."""
    try:
        platforms = await bundle_ops.inspect_image_platforms(image, tls_verify=tls_verify)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except bundle_ops.PlatformProbeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"探测镜像架构失败：{exc}") from exc
    return {"image": image.strip(), "platforms": platforms}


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
def list_registry_images(
    registry: str,
    pagination: PaginationQuery,
    q: str = Query("", max_length=100),
    db: Session = Depends(get_db),
):
    return svc.list_registry_images(
        db,
        registry=registry,
        q=q,
        page=pagination.page,
        page_size=pagination.page_size,
        offset=pagination.offset,
    )


@router.post("/registries/refresh")
async def refresh_registries(registry: str = Query("", max_length=200), db: Session = Depends(get_db)):
    return await svc.refresh_registry_cache(db, registry=registry)
