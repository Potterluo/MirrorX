"""Image search service: aggregate catalogs, list tags, and probe mirrors."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Sequence

import aiohttp

from app.config import settings
from app.core.errors import MirrorXError
from app.features.images.config import (
    SearchProviderSpec,
    get_mirrors,
    get_search_providers,
)
from app.features.images.providers import (
    ProviderError,
    ProviderSearchResult,
    fetch_dockerhub_tags,
    search_with_provider,
)
from app.features.images.registry import (
    RegistryEndpoint,
    build_locations,
    check_manifest,
    fetch_tags,
    find_location,
    resolve_reference,
    validate_tag,
)
from app.features.images.schemas import (
    ImageAvailabilityResponse,
    ImageAvailabilitySource,
    ImageMirrorInfo,
    ImageSearchItem,
    ImageSearchResponse,
    ImageSearchSourceStatus,
    ImageSearchSourcesResponse,
    ImageSourceInfo,
    ImageTagsResponse,
)

logger = logging.getLogger(__name__)

_MAX_QUERY_LENGTH = 128
_MAX_PAGE = 100
_MAX_PAGE_SIZE = 50


def _disabled_error() -> MirrorXError:
    return MirrorXError(
        "Image search is disabled on this MirrorX instance (IMAGE_SEARCH_ENABLED=false).",
        "IMAGE_SEARCH_DISABLED",
        503,
    )


def _ensure_enabled() -> None:
    if not settings.IMAGE_SEARCH_ENABLED:
        raise _disabled_error()


def _session(timeout: float) -> aiohttp.ClientSession:
    return aiohttp.ClientSession(
        trust_env=True,
        timeout=aiohttp.ClientTimeout(total=max(timeout * 2.0, 2.0)),
    )


def get_sources() -> ImageSearchSourcesResponse:
    """Return enabled search providers and configured mirrors."""
    if not settings.IMAGE_SEARCH_ENABLED:
        return ImageSearchSourcesResponse(enabled=False, sources=[], mirrors=[])
    providers = get_search_providers()
    sources = [
        ImageSourceInfo(
            id=spec.id,
            name=spec.name,
            kind=spec.kind,  # type: ignore[arg-type]
            registry=spec.registry,
            description=spec.description,
            builtin=spec.builtin,
            searchable=True,
        )
        for spec in providers
    ]
    mirrors = [
        ImageMirrorInfo(
            id=mirror.id,
            name=mirror.name,
            upstream=mirror.upstream,  # type: ignore[arg-type]
            registry=mirror.registry,
            scheme=mirror.scheme,
            prefix=mirror.prefix,
            auto_select=mirror.auto_select,
            description=mirror.description,
        )
        for mirror in get_mirrors()
    ]
    return ImageSearchSourcesResponse(enabled=True, sources=sources, mirrors=mirrors)


def _select_providers(source: str | None) -> list[SearchProviderSpec]:
    providers = get_search_providers()
    if not providers:
        raise MirrorXError(
            "No image search sources are configured. Configure IMAGE_SEARCH_MIRRORS "
            "(with search enabled) or IMAGE_SEARCH_REGISTRIES, or re-enable "
            "IMAGE_SEARCH_PUBLIC_SOURCES.",
            "IMAGE_SEARCH_NO_SOURCES",
            503,
        )
    normalized = (source or "").strip().lower()
    if not normalized or normalized == "all":
        return providers
    requested = [part.strip() for part in normalized.split(",") if part.strip()]
    by_id = {spec.id: spec for spec in providers}
    selected: list[SearchProviderSpec] = []
    unknown: list[str] = []
    for provider_id in requested:
        spec = by_id.get(provider_id)
        if spec is None:
            unknown.append(provider_id)
            continue
        if spec not in selected:
            selected.append(spec)
    if unknown:
        raise MirrorXError(
            f"Unknown image search source(s): {', '.join(unknown)}",
            "INVALID_IMAGE_SEARCH_SOURCE",
            400,
            {"unknown": unknown, "available_sources": [spec.id for spec in providers]},
        )
    if not selected:
        raise MirrorXError(
            "At least one image search source is required",
            "INVALID_IMAGE_SEARCH_SOURCE",
            400,
            {"available_sources": [spec.id for spec in providers]},
        )
    return selected


def _validate_query(query: str) -> str:
    cleaned = " ".join((query or "").split())
    if not cleaned:
        raise MirrorXError("Search query is required", "INVALID_SEARCH_QUERY", 400)
    if len(cleaned) > _MAX_QUERY_LENGTH:
        raise MirrorXError(
            f"Search query is too long (max {_MAX_QUERY_LENGTH} characters)",
            "INVALID_SEARCH_QUERY",
            400,
            {"max_length": _MAX_QUERY_LENGTH},
        )
    return cleaned


@dataclass
class _ProviderOutcome:
    spec: SearchProviderSpec
    result: ProviderSearchResult | None
    error: str | None
    elapsed_ms: int


async def _run_provider(
    session: aiohttp.ClientSession,
    spec: SearchProviderSpec,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> _ProviderOutcome:
    start = time.monotonic()
    try:
        result = await search_with_provider(session, spec, query, page, page_size, timeout)
        return _ProviderOutcome(spec, result, None, int((time.monotonic() - start) * 1000))
    except ProviderError as exc:
        return _ProviderOutcome(spec, None, str(exc)[:300], int((time.monotonic() - start) * 1000))
    except Exception:
        logger.exception("Unexpected image search provider failure (source=%s)", spec.id)
        return _ProviderOutcome(
            spec,
            None,
            "搜索来源内部错误",
            int((time.monotonic() - start) * 1000),
        )


def _interleave(
    items_per_source: Sequence[Sequence[ImageSearchItem]],
    *,
    dedupe: bool = True,
) -> list[ImageSearchItem]:
    """Interleave equal-rank results, optionally deduping across sources.

    Proxy search providers mirror the Docker Hub catalog, so when the official
    API is available their results deduplicate against it; if the official API
    fails, proxy results naturally become the surviving representative. The
    Web UI requests ``dedupe=false`` to keep every source's own bucket for its
    client-side source tabs and deduplicates only the "全部来源" view.
    """
    merged: list[ImageSearchItem] = []
    seen_references: set[str] = set()
    max_length = max((len(items) for items in items_per_source), default=0)
    for index in range(max_length):
        for items in items_per_source:
            if index < len(items):
                item = items[index]
                if dedupe:
                    if item.reference in seen_references:
                        continue
                    seen_references.add(item.reference)
                merged.append(item)
    return merged


async def search_images(
    query: str,
    *,
    source: str | None = None,
    page: int = 1,
    page_size: int = 12,
    dedupe: bool = True,
) -> ImageSearchResponse:
    """Search one or more providers concurrently; isolate per-source failures."""
    _ensure_enabled()
    cleaned_query = _validate_query(query)
    if page < 1 or page > _MAX_PAGE:
        raise MirrorXError(
            f"page must be between 1 and {_MAX_PAGE}",
            "INVALID_SEARCH_PAGE",
            400,
            {"page": page, "max_page": _MAX_PAGE},
        )
    if page_size < 1 or page_size > _MAX_PAGE_SIZE:
        raise MirrorXError(
            f"page_size must be between 1 and {_MAX_PAGE_SIZE}",
            "INVALID_SEARCH_PAGE_SIZE",
            400,
            {"page_size": page_size, "max_page_size": _MAX_PAGE_SIZE},
        )
    providers = _select_providers(source)
    timeout = max(float(settings.IMAGE_SEARCH_TIMEOUT), 0.1)

    async with _session(timeout) as session:
        outcomes = await asyncio.gather(
            *[
                _run_provider(session, spec, cleaned_query, page, page_size, timeout)
                for spec in providers
            ]
        )

    source_statuses: list[ImageSearchSourceStatus] = []
    ok_buckets: list[list[ImageSearchItem]] = []
    for outcome in outcomes:
        if outcome.result is None:
            source_statuses.append(
                ImageSearchSourceStatus(
                    id=outcome.spec.id,
                    name=outcome.spec.name,
                    status="error",
                    error=outcome.error or "搜索失败",
                    elapsed_ms=outcome.elapsed_ms,
                )
            )
            continue
        bucket = outcome.result.items
        ok_buckets.append(bucket)
        source_statuses.append(
            ImageSearchSourceStatus(
                id=outcome.spec.id,
                name=outcome.spec.name,
                status="ok",
                count=len(bucket),
                total=outcome.result.total,
                has_more=outcome.result.has_more,
                elapsed_ms=outcome.elapsed_ms,
            )
        )

    return ImageSearchResponse(
        query=cleaned_query,
        page=page,
        page_size=page_size,
        results=_interleave(ok_buckets, dedupe=dedupe),
        sources=source_statuses,
        has_more=any(status.has_more for status in source_statuses if status.status == "ok"),
    )


def _natural_tag_key(tag: str) -> tuple:
    parts = re.split(r"(\d+)", tag.lower())
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts if part != "")


def _sort_tags(tags: Sequence[str]) -> list[str]:
    unique = list(dict.fromkeys(tags))
    ordered = sorted(unique, key=_natural_tag_key, reverse=True)
    if "latest" in ordered:
        ordered.remove("latest")
        ordered.insert(0, "latest")
    return ordered


async def list_image_tags(reference: str, source: str | None = None) -> ImageTagsResponse:
    """List tags for a repository, falling back through available mirrors."""
    _ensure_enabled()
    resolved = resolve_reference(reference)
    if source:
        # Raises INVALID_IMAGE_SOURCE when the id does not belong to this repo.
        candidates: list[RegistryEndpoint] = [find_location(resolved, source)]
    else:
        candidates = build_locations(resolved)
    timeout = max(float(settings.IMAGE_SEARCH_TIMEOUT), 0.1)

    # Docker Hub's Registry /tags/list page is alphabetical (oldest first) and
    # misses `latest` for large repos. Prefer the Hub tags API for the direct
    # Docker Hub location; explicit mirror choices and fallbacks still use
    # Registry v2 /tags/list below.
    if resolved.upstream == "dockerhub" and (not source or source.strip() == "docker.io"):
        try:
            async with _session(timeout) as hub_session:
                hub_tags, hub_truncated = await fetch_dockerhub_tags(
                    hub_session, resolved.path, timeout
                )
            direct = candidates[0]
            return ImageTagsResponse(
                reference=resolved.reference,
                registry=resolved.registry,
                repository=resolved.path,
                source=direct.location_info(resolved.path),
                tags=_sort_tags(hub_tags),
                truncated=hub_truncated,
            )
        except Exception as exc:
            logger.info("Docker Hub tags API failed for %s, trying Registry v2: %s", resolved.reference, exc)

    async with _session(timeout) as session:

        async def attempt(location: RegistryEndpoint):
            try:
                tags, truncated = await fetch_tags(session, location, resolved.path, timeout)
                return location, tags, truncated, None
            except Exception as exc:  # fall back to the next configured location
                return location, None, False, str(exc)

        outcomes = await asyncio.gather(*(attempt(location) for location in candidates))

    for location, tags, truncated, error in outcomes:
        if tags:
            return ImageTagsResponse(
                reference=resolved.reference,
                registry=resolved.registry,
                repository=resolved.path,
                source=location.location_info(resolved.path),
                tags=_sort_tags(tags),
                truncated=truncated,
            )

    details = [
        {"id": location.id, "registry": location.registry, "error": error}
        for location, _, _, error in outcomes
    ]
    summary = "; ".join(
        f"{location.name}: {error}" for location, _, _, error in outcomes[:3] if error
    )
    raise MirrorXError(
        f"无法获取 {resolved.reference} 的标签列表"
        + (f"（{summary}）" if summary else ""),
        "IMAGE_TAGS_UNAVAILABLE",
        502,
        {"reference": resolved.reference, "attempts": details},
    )


async def check_image_availability(reference: str, tag: str | None = None) -> ImageAvailabilityResponse:
    """Probe the manifest on the origin and every configured mirror concurrently."""
    _ensure_enabled()
    resolved = resolve_reference(reference)
    tag_value = validate_tag(tag if tag else (resolved.tag or "latest"))
    locations = build_locations(resolved)
    timeout = max(float(settings.IMAGE_SEARCH_TIMEOUT), 0.1)

    async with _session(timeout) as session:

        async def probe(location: RegistryEndpoint) -> ImageAvailabilitySource:
            start = time.monotonic()
            outcome = await check_manifest(session, location, resolved.path, tag_value, timeout)
            latency_ms = int((time.monotonic() - start) * 1000)
            return ImageAvailabilitySource(
                id=location.id,
                name=location.name,
                kind=location.kind,  # type: ignore[arg-type]
                registry=location.registry,
                upstream=location.upstream,
                available=outcome.available,
                status=outcome.status,  # type: ignore[arg-type]
                image=location.image_ref(resolved.path, tag_value),
                latency_ms=latency_ms,
                digest=outcome.digest,
                auto_select=location.auto_select,
                error=outcome.error,
            )

        results = await asyncio.gather(*(probe(location) for location in locations))

    return ImageAvailabilityResponse(reference=resolved.reference, tag=tag_value, results=list(results))
