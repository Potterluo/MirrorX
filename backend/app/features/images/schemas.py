"""Image search, tag listing, and mirror availability schemas."""

from typing import Literal, Optional

from pydantic import BaseModel, Field


SourceKind = Literal["dockerhub", "quay", "ghcr", "registry", "aityp", "proxy"]
UpstreamKind = Literal["dockerhub", "quay", "ghcr"]


class ImageSourceInfo(BaseModel):
    """A searchable upstream catalog (or a configured Registry v2)."""

    id: str = Field(description="Stable provider id used as the search `source` parameter")
    name: str = Field(description="Human-readable display name")
    kind: SourceKind = Field(description="Built-in provider kind or custom Registry v2 catalog")
    registry: str = Field(description="Canonical registry host for results from this source")
    description: str = ""
    builtin: bool = True
    searchable: bool = True


class ImageMirrorInfo(BaseModel):
    """A configured proxy/mirror registry used for availability probing."""

    id: str = Field(description="Stable mirror id")
    name: str
    upstream: UpstreamKind = Field(description="Upstream catalog this mirror proxies")
    registry: str = Field(description="Mirror registry host (without scheme)")
    scheme: str = "https"
    prefix: str = Field("", description="Optional repository path prefix for path-prefix proxies, e.g. 'docker'")
    auto_select: bool = Field(True, description="Whether automatic source selection may choose this mirror")
    description: str = ""


class ImageSearchSourcesResponse(BaseModel):
    """Result of GET /api/images/sources."""

    enabled: bool = True
    sources: list[ImageSourceInfo] = Field(default_factory=list)
    mirrors: list[ImageMirrorInfo] = Field(default_factory=list)


class ImageSearchItem(BaseModel):
    """One repository returned by a search provider (no tag is selected yet)."""

    source: str = Field(description="Provider id that returned this item")
    source_name: str = Field(description="Provider display name")
    registry: str = Field(description="Canonical upstream registry host")
    repository: str = Field(description="Repository path on the upstream registry, e.g. library/nginx")
    reference: str = Field(description="Full repository reference without tag, e.g. docker.io/library/nginx")
    name: str = Field(description="Display name as returned by the provider")
    description: str = ""
    url: str = Field("", description="Human-facing repository or package page")
    official: bool = False
    stars: Optional[int] = None
    pulls: Optional[int] = None
    updated_at: Optional[str] = None
    latest_tag: Optional[str] = None


class ImageSearchSourceStatus(BaseModel):
    """Per-provider outcome for one search request; failures are isolated."""

    id: str
    name: str
    status: Literal["ok", "error"] = "ok"
    count: int = 0
    total: Optional[int] = None
    has_more: bool = False
    error: Optional[str] = None
    elapsed_ms: int = 0


class ImageSearchResponse(BaseModel):
    """Result of GET /api/images/search.

    `page` and `page_size` are applied to each selected provider; when searching
    multiple sources, results from each provider are interleaved by rank.
    """

    query: str
    page: int
    page_size: int
    results: list[ImageSearchItem] = Field(default_factory=list)
    sources: list[ImageSearchSourceStatus] = Field(default_factory=list)
    has_more: bool = False


class ImageLocationInfo(BaseModel):
    """An origin or mirror registry that can serve a particular repository."""

    id: str = Field(description="Stable location id; pass to /api/images/tags as `source`")
    name: str
    kind: Literal["upstream", "mirror"] = "upstream"
    registry: str = Field(description="Registry host used in the image reference")
    upstream: str = Field(description="Upstream provider id or custom provider id")
    image: str = Field(description="Repository reference (optionally with :tag) on this location")


class ImageTagsResponse(BaseModel):
    """Result of GET /api/images/tags."""

    reference: str = Field(description="Canonical upstream repository reference")
    registry: str
    repository: str = Field(description="Repository path on the upstream registry")
    source: ImageLocationInfo
    tags: list[str] = Field(default_factory=list)
    truncated: bool = False


class ImageAvailabilitySource(BaseModel):
    """Manifest reachability for one source/mirror candidate."""

    id: str
    name: str
    kind: Literal["upstream", "mirror"] = "upstream"
    registry: str
    upstream: str
    available: Optional[bool] = Field(
        None,
        description="true = manifest found; false = rejected/not found; null = transient probe failure",
    )
    status: Literal["available", "unavailable", "error"] = "error"
    image: str = Field(description="Full pull reference including tag on this candidate")
    latency_ms: Optional[int] = None
    digest: Optional[str] = None
    auto_select: bool = Field(True, description="Whether the Web UI may auto-select this source; false requires manual choice")
    error: Optional[str] = None


class ImageAvailabilityResponse(BaseModel):
    """Result of GET /api/images/availability."""

    reference: str = Field(description="Canonical upstream repository reference")
    tag: str
    results: list[ImageAvailabilitySource] = Field(default_factory=list)


__all__ = [
    "SourceKind",
    "UpstreamKind",
    "ImageSourceInfo",
    "ImageMirrorInfo",
    "ImageSearchSourcesResponse",
    "ImageSearchItem",
    "ImageSearchSourceStatus",
    "ImageSearchResponse",
    "ImageLocationInfo",
    "ImageTagsResponse",
    "ImageAvailabilitySource",
    "ImageAvailabilityResponse",
]
