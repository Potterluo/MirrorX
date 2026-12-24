"""Configuration parsing for image search sources and proxy mirrors.

Mirrors are deliberately configured by the operator through environment
variables (never accepted from an API request). This keeps the outbound probe
targets bounded: users can select only configured locations, not arbitrary URLs.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from app.config import settings

logger = logging.getLogger(__name__)

_BUILTIN_UPSTREAMS = {"dockerhub", "quay", "ghcr"}
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::\d{1,5})?$")
_PREFIX_RE = re.compile(
    r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)*$"
)

# Safety cap for tag listing. It is intentionally much larger than any
# "first screen" limit: common large images (e.g. nginx with ~1,500 tags) are
# returned completely; `truncated` is true only when a registry exceeds this.
MAX_IMAGE_TAGS = 3000

# Built-in public mirrors. Public proxies are operated by third parties and
# change over time; operators can override the list via IMAGE_SEARCH_MIRRORS.
DEFAULT_MIRRORS: tuple[dict, ...] = (
    {
        "id": "docker-1ms",
        "name": "1ms 镜像加速",
        "upstream": "dockerhub",
        "registry": "docker.1ms.run",
        "description": "Docker Hub 代理，支持标签列表",
        "search": True,
        "search_name": "1ms 镜像搜索",
    },
    {
        "id": "docker-daocloud",
        "name": "DaoCloud 镜像站",
        "upstream": "dockerhub",
        "registry": "docker.m.daocloud.io",
        "description": "Docker Hub 代理（不提供标签列表，可探测 manifest）",
    },
    {
        "id": "gh-proxy",
        "name": "gh-proxy 镜像",
        "upstream": "dockerhub",
        "registry": "gh-proxy.org",
        "prefix": "docker",
        "auto_select": False,
        "description": "Docker Hub 代理（gh-proxy.org/docker 路径前缀，支持标签列表与拉取）",
    },
    {
        "id": "gh-proxy-v4",
        "name": "gh-proxy IPv4 镜像",
        "upstream": "dockerhub",
        "registry": "v4.gh-proxy.org",
        "prefix": "docker",
        "auto_select": False,
        "description": "Docker Hub 代理（gh-proxy.org IPv4 入口，/docker 路径前缀）",
    },
    {
        "id": "gh-proxy-v6",
        "name": "gh-proxy IPv6 镜像",
        "upstream": "dockerhub",
        "registry": "v6.gh-proxy.org",
        "prefix": "docker",
        "auto_select": False,
        "description": "Docker Hub 代理（gh-proxy.org IPv6 入口，/docker 路径前缀）",
    },
    {
        "id": "gh-proxy-cdn",
        "name": "gh-proxy CDN 镜像",
        "upstream": "dockerhub",
        "registry": "cdn.gh-proxy.org",
        "prefix": "docker",
        "auto_select": False,
        "description": "Docker Hub 代理（gh-proxy.org CDN 入口，/docker 路径前缀）",
    },
    {
        "id": "ghcr-nju",
        "name": "南京大学 GHCR 镜像",
        "upstream": "ghcr",
        "registry": "ghcr.nju.edu.cn",
        "description": "GHCR 镜像代理",
    },
    {
        "id": "ghcr-daocloud",
        "name": "DaoCloud GHCR 镜像",
        "upstream": "ghcr",
        "registry": "ghcr.m.daocloud.io",
        "description": "GHCR 代理（不提供标签列表，可探测 manifest）",
    },
    {
        "id": "quay-nju",
        "name": "南京大学 Quay 镜像",
        "upstream": "quay",
        "registry": "quay.nju.edu.cn",
        "description": "Quay.io 镜像代理",
    },
    {
        "id": "quay-daocloud",
        "name": "DaoCloud Quay 镜像",
        "upstream": "quay",
        "registry": "quay.m.daocloud.io",
        "description": "Quay 代理（不提供标签列表，可探测 manifest）",
    },
)


@dataclass(frozen=True)
class MirrorSpec:
    id: str
    name: str
    upstream: str
    registry: str
    scheme: str = "https"
    prefix: str = ""
    auto_select: bool = True
    description: str = ""
    search: bool = False
    search_registry: str = ""
    search_name: str = ""


@dataclass(frozen=True)
class CustomRegistrySpec:
    id: str  # provider id, e.g. registry-harbor
    name: str
    registry: str
    scheme: str = "https"
    tls_verify: bool = True
    description: str = ""
    builtin: bool = False


@dataclass(frozen=True)
class SearchProviderSpec:
    id: str  # dockerhub | quay | ghcr | registry-<id>
    name: str
    kind: str  # dockerhub | quay | ghcr | registry
    registry: str
    description: str = ""
    builtin: bool = True
    custom: CustomRegistrySpec | None = field(default=None, repr=False)
    # Docker Search-compatible proxy endpoint (kind="proxy"): the API host is
    # separate from the canonical registry put into result references.
    api_host: str | None = None
    api_scheme: str = "https"


# Search-only default provider: 轩辕's pull mirror (docker.xuanyuan.me)
# currently returns 403 for downloads/probes, so it is intentionally not part
# of DEFAULT_MIRRORS. Its Docker Search-compatible API still works and remains
# available as a default search source. Override IMAGE_SEARCH_MIRRORS to
# disable/reconfigure proxy search providers as usual.
DEFAULT_SEARCH_ONLY_PROVIDERS: tuple[SearchProviderSpec, ...] = (
    SearchProviderSpec(
        id="proxy-docker-xuanyuan",
        name="轩辕镜像搜索",
        kind="proxy",
        registry="docker.io",
        description="通过 docker.xuanyuan.run 的 Docker Search 兼容接口搜索 Docker Hub（仅搜索，不参与下载/探测）",
        builtin=False,
        api_host="docker.xuanyuan.run",
        api_scheme="https",
    ),
)


def _parse_json_list(raw: str, env_name: str) -> list[dict]:
    """Parse a JSON-array setting; invalid config is logged and ignored."""
    value = (raw or "").strip()
    if not value or value.lower() == "none":
        return []
    try:
        data = json.loads(value)
    except json.JSONDecodeError as exc:
        logger.warning("Ignoring invalid %s configuration: %s", env_name, exc)
        return []
    if not isinstance(data, list):
        logger.warning("Ignoring %s configuration: expected a JSON array", env_name)
        return []
    return [item for item in data if isinstance(item, dict)]


def _clean_id(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip().lower()
    return candidate if _ID_RE.fullmatch(candidate) else None


def _clean_host(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip().lower()
    if candidate.startswith("https://"):
        candidate = candidate[len("https://"):]
    elif candidate.startswith("http://"):
        candidate = candidate[len("http://"):]
    candidate = candidate.rstrip("/")
    if candidate.endswith("/v2"):
        candidate = candidate[:-3]
    return candidate if _HOST_RE.fullmatch(candidate) else None


def _clean_scheme(value: object) -> str:
    return "http" if isinstance(value, str) and value.strip().lower() == "http" else "https"


def _clean_prefix(value: object) -> str:
    if not isinstance(value, str):
        return ""
    candidate = value.strip().strip("/").lower()
    if not candidate or len(candidate) > 128 or not _PREFIX_RE.fullmatch(candidate):
        return ""
    return candidate


def get_mirrors() -> list[MirrorSpec]:
    """Return configured proxy mirrors in order (built-ins by default)."""
    raw = settings.IMAGE_SEARCH_MIRRORS
    data = DEFAULT_MIRRORS if not (raw or "").strip() else _parse_json_list(raw, "IMAGE_SEARCH_MIRRORS")

    mirrors: list[MirrorSpec] = []
    seen_ids: set[str] = set()
    seen_targets: set[tuple[str, str, str]] = set()
    for item in data:
        upstream = str(item.get("upstream") or "").strip().lower()
        registry = _clean_host(item.get("registry"))
        if upstream not in _BUILTIN_UPSTREAMS or not registry:
            logger.warning("Ignoring invalid mirror entry: %r", item.get("id") or item.get("registry"))
            continue
        mirror_id = _clean_id(item.get("id") or f"{upstream}-{registry}")
        if not mirror_id or mirror_id in seen_ids or mirror_id in {"docker.io", "quay.io", "ghcr.io", "all"}:
            logger.warning("Ignoring mirror with missing/duplicate/reserved id: %r", item.get("id"))
            continue
        prefix_raw = item.get("prefix")
        prefix = _clean_prefix(prefix_raw)
        if prefix_raw and not prefix:
            logger.warning("Ignoring invalid mirror path prefix: %r", prefix_raw)
        target = (upstream, registry, prefix)
        if target in seen_targets:
            continue
        name = str(item.get("name") or mirror_id).strip()[:80] or mirror_id
        search_registry_raw = item.get("search_registry")
        search_registry = (
            _clean_host(search_registry_raw) if search_registry_raw else registry
        ) or registry
        search_enabled = (
            item.get("search") is True or bool(search_registry_raw)
        ) and upstream == "dockerhub"
        search_name = ""
        if search_enabled:
            search_name = str(
                item.get("search_name") or f"{name} 镜像搜索"
            ).strip()[:80] or f"{name} 镜像搜索"
        mirrors.append(
            MirrorSpec(
                id=mirror_id,
                name=name,
                upstream=upstream,
                registry=registry,
                scheme=_clean_scheme(item.get("scheme")),
                prefix=prefix,
                auto_select=item.get("auto_select") is not False,
                description=str(item.get("description") or "").strip()[:240],
                search=search_enabled,
                search_registry=search_registry if search_enabled else "",
                search_name=search_name,
            )
        )
        seen_ids.add(mirror_id)
        seen_targets.add(target)
    return mirrors


def get_custom_registries() -> list[SearchProviderSpec]:
    """Return user-configured Registry v2 catalogs as search providers."""
    providers: list[SearchProviderSpec] = []
    seen: set[str] = set()
    for item in _parse_json_list(settings.IMAGE_SEARCH_REGISTRIES, "IMAGE_SEARCH_REGISTRIES"):
        raw_id = _clean_id(item.get("id"))
        registry = _clean_host(item.get("registry"))
        if not raw_id or not registry:
            logger.warning("Ignoring invalid search registry entry: %r", item.get("id"))
            continue
        provider_id = f"registry-{raw_id}"
        if provider_id in seen:
            continue
        seen.add(provider_id)
        name = str(item.get("name") or raw_id).strip()[:80] or raw_id
        scheme = _clean_scheme(item.get("scheme"))
        tls_verify = item.get("tls_verify", True)
        if not isinstance(tls_verify, bool):
            tls_verify = True
        custom = CustomRegistrySpec(
            id=provider_id,
            name=name,
            registry=registry,
            scheme=scheme,
            tls_verify=tls_verify,
            description=str(item.get("description") or "").strip()[:240],
        )
        providers.append(
            SearchProviderSpec(
                id=provider_id,
                name=name,
                kind="registry",
                registry=registry,
                description=custom.description or "通过 Registry v2 /_catalog 搜索",
                builtin=False,
                custom=custom,
            )
        )
    return providers


def _upstream_providers() -> list[SearchProviderSpec]:
    return [
        SearchProviderSpec(
            id="dockerhub",
            name="Docker Hub",
            kind="dockerhub",
            registry="docker.io",
            description="Docker Hub 官方仓库搜索 API",
        ),
        SearchProviderSpec(
            id="quay",
            name="Quay.io",
            kind="quay",
            registry="quay.io",
            description="Quay.io 公开仓库搜索 API",
        ),
        SearchProviderSpec(
            id="ghcr",
            name="GHCR",
            kind="ghcr",
            registry="ghcr.io",
            description="GitHub Container Registry 公开包搜索（网页接口）",
        ),
    ]


def _aityp_provider() -> SearchProviderSpec:
    return SearchProviderSpec(
        id="aityp",
        name="渡渡鸟同步站",
        kind="aityp",
        registry="docker.aityp.com",
        description="渡渡鸟公开 API：检索已同步缓存的 Docker Hub / GHCR / Quay 镜像",
    )


def _proxy_search_providers() -> list[SearchProviderSpec]:
    raw = (settings.IMAGE_SEARCH_MIRRORS or "").strip()
    providers: list[SearchProviderSpec] = []
    if not raw:
        # Default configuration keeps 轩辕 as a search-only source even though
        # its pull mirror is excluded from DEFAULT_MIRRORS.
        providers.extend(DEFAULT_SEARCH_ONLY_PROVIDERS)
    providers.extend(
        SearchProviderSpec(
            id=f"proxy-{mirror.id}",
            name=mirror.search_name or f"{mirror.name} 镜像搜索",
            kind="proxy",
            registry="docker.io",
            description=(
                f"通过 {mirror.search_registry or mirror.registry} 的 "
                "Docker Search 兼容接口搜索 Docker Hub"
            ),
            builtin=False,
            api_host=mirror.search_registry or mirror.registry,
            api_scheme=mirror.scheme,
        )
        for mirror in get_mirrors()
        if mirror.search and mirror.upstream == "dockerhub"
    )
    return providers


def get_search_providers() -> list[SearchProviderSpec]:
    """Return search providers enabled for this deployment.

    ``IMAGE_SEARCH_PUBLIC_SOURCES=false`` removes the built-in public catalog
    providers for intranet-only deployments while keeping configured proxy
    search providers and custom Registry v2 catalogs.
    """
    providers: list[SearchProviderSpec] = []
    if settings.IMAGE_SEARCH_PUBLIC_SOURCES:
        providers.extend(_upstream_providers())
    providers.extend(_proxy_search_providers())
    if settings.IMAGE_SEARCH_PUBLIC_SOURCES:
        providers.append(_aityp_provider())
    providers.extend(get_custom_registries())
    return providers


def get_known_providers() -> list[SearchProviderSpec]:
    """Return every known provider spec regardless of the public-source toggle.

    Used for reference resolution and origin/mirror location building so that
    built-in registry namespaces (docker.io/quay.io/ghcr.io) remain usable
    with configured internal mirrors even when public search is disabled.
    """
    return (
        _upstream_providers()
        + _proxy_search_providers()
        + [_aityp_provider()]
        + get_custom_registries()
    )
