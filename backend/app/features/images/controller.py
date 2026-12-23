"""REST endpoints for image search, tags, and proxy mirror availability."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.features.images import service
from app.features.images.schemas import (
    ImageAvailabilityResponse,
    ImageSearchResponse,
    ImageSearchSourcesResponse,
    ImageTagsResponse,
)
from app.schemas import ERROR_RESPONSES

router = APIRouter(prefix="/images", tags=["image-search"], responses=ERROR_RESPONSES)


@router.get(
    "/sources",
    response_model=ImageSearchSourcesResponse,
    summary="List image search providers and configured proxy mirrors",
)
def list_image_sources():
    """Return the enabled provider ids and mirror ids used by the search UI."""
    return service.get_sources()


@router.get(
    "/search",
    response_model=ImageSearchResponse,
    summary="Search container image repositories across registries",
)
async def search_images(
    q: str = Query(..., min_length=1, max_length=128, description="Image/repository name or provider-specific query"),
    source: str | None = Query(
        None,
        description="Provider id(s), comma-separated; omitted or 'all' searches every enabled provider",
    ),
    page: int = Query(1, ge=1, le=100),
    page_size: int = Query(12, ge=1, le=50),
    dedupe: bool = Query(
        True,
        description="Deduplicate repository references across providers; false keeps each provider's own results for client-side source tabs",
    ),
):
    """Aggregate Docker Hub, Quay, GHCR and custom Registry v2 catalog results.

    Also includes configured Docker Search-compatible proxy providers and
    docker.aityp.com's cached-index API. Failures are isolated per provider:
    the response carries each provider's status instead of failing the whole
    request. `page`/`page_size` apply to each selected provider; interleaved
    results are deduplicated by canonical repository reference by default.
    Pass `dedupe=false` to retain each provider's own items (the Web UI does
    this so source tabs can filter locally and dedupe only "all sources").
    """
    return await service.search_images(
        q,
        source=source,
        page=page,
        page_size=page_size,
        dedupe=dedupe,
    )


@router.get(
    "/tags",
    response_model=ImageTagsResponse,
    summary="List tags for a repository from the best available source",
)
async def list_image_tags(
    reference: str = Query(..., min_length=1, max_length=300, description="Repository reference; a trailing :tag is ignored"),
    source: str | None = Query(
        None,
        description="Optional location id from /availability (e.g. docker.1ms.run or ghcr-nju); omitted = auto fallback",
    ),
):
    """Return all tags (up to the 3000-tag safety cap) sorted with `latest` first."""
    return await service.list_image_tags(reference, source=source)


@router.get(
    "/availability",
    response_model=ImageAvailabilityResponse,
    summary="Probe origin and proxy mirrors for a repository tag",
)
async def check_image_availability(
    reference: str = Query(..., min_length=1, max_length=300, description="Repository reference (mirror host aliases are accepted)"),
    tag: str | None = Query(None, max_length=128, description="Tag to probe; defaults to `latest`"),
):
    """Run concurrent manifest HEAD checks against configured origins and mirrors.

    Only registries enabled in MirrorX configuration are contacted. Each result
    has status available/unavailable/error; network timeouts are `error` with
    `available=null`, not a claim that the image is absent.
    """
    return await service.check_image_availability(reference, tag=tag)
