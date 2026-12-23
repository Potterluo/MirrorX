"""Search providers for Docker Hub, Quay.io, GHCR, and Registry v2 catalogs.

Each provider normalizes its results to :class:`ImageSearchItem` with a
canonical upstream reference (``<registry>/<repository>``, no tag).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import aiohttp

from app.config import settings
from app.features.images.config import MAX_IMAGE_TAGS, SearchProviderSpec
from app.features.images.registry import RegistryEndpoint, RegistryAccessError, fetch_catalog
from app.features.images.schemas import ImageSearchItem

logger = logging.getLogger(__name__)

_REPO_PATH_RE = re.compile(
    r"^[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*"
    r"(?:/[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*)*$"
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_TAG_VALUE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$")
_GH_EMBEDDED_RE = re.compile(
    r'<script[^>]*data-target="react-app\.embeddedData"[^>]*>(.*?)</script>',
    re.DOTALL,
)
_USER_AGENT = f"MirrorX/{settings.APP_VERSION} (image-search)"

# Custom registry catalogs are cached briefly to avoid hammering /_catalog.
_CATALOG_TTL_SECONDS = 60.0
_catalog_cache: dict[str, tuple[float, list[str]]] = {}

# Tags are fetched page by page. The cap is a safety limit (not a first-screen
# limit): a repository with 1,465 tags returns all 1,465, and `truncated` is
# true only if the registry reports more tags than this cap.
DOCKERHUB_TAG_PAGE_SIZE = 100
DOCKERHUB_TAG_CONCURRENCY = 6
_AITYP_ALLOWED_REGISTRIES = {"docker.io", "quay.io", "ghcr.io"}


class ProviderError(Exception):
    """A search provider failed; surfaced per-source without failing others."""


@dataclass
class ProviderSearchResult:
    items: list[ImageSearchItem] = field(default_factory=list)
    total: int | None = None
    has_more: bool = False


def _clean_text(value: Any, limit: int = 240) -> str:
    if not isinstance(value, str):
        return ""
    text = html.unescape(_HTML_TAG_RE.sub(" ", value))
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _short_error(exc: BaseException, limit: int = 180) -> str:
    text = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return text[:limit]


async def _get_body(
    session: aiohttp.ClientSession,
    url: str,
    *,
    params: dict[str, str],
    headers: dict[str, str],
    timeout: float,
    provider_name: str,
) -> bytes:
    request_headers = {"User-Agent": _USER_AGENT, **headers}
    try:
        async with asyncio.timeout(timeout):
            async with session.get(
                url,
                params=params,
                headers=request_headers,
                allow_redirects=True,
                ssl=settings.IMAGE_SEARCH_TLS_VERIFY,
            ) as response:
                body = await response.read()
                status = response.status
    except TimeoutError:
        raise ProviderError(f"{provider_name} 搜索请求超时") from None
    except (aiohttp.ClientError, OSError) as exc:
        raise ProviderError(f"{provider_name} 搜索请求失败：{_short_error(exc)}") from exc

    if status == 429:
        raise ProviderError(f"{provider_name} 搜索接口限流（HTTP 429），请稍后再试")
    if status in (401, 403):
        raise ProviderError(f"{provider_name} 搜索接口拒绝访问（HTTP {status}）")
    if status != 200:
        raise ProviderError(f"{provider_name} 搜索接口返回 HTTP {status}")
    return body


def _load_json_body(body: bytes, provider_name: str) -> dict[str, Any]:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderError(f"{provider_name} 搜索响应不是有效 JSON") from exc
    if not isinstance(data, dict):
        raise ProviderError(f"{provider_name} 搜索响应格式异常")
    return data


def _dockerhub_item(
    entry: dict[str, Any],
    *,
    source: str,
    source_name: str,
    name_key: str,
    description_key: str,
) -> ImageSearchItem | None:
    """Normalize one Docker Hub v2/v1 search record into an ImageSearchItem."""
    repo_name = str(entry.get(name_key) or "").strip().strip("/")
    if not repo_name:
        return None
    lowered = repo_name.lower()
    path = lowered if "/" in lowered else f"library/{lowered}"
    if not _REPO_PATH_RE.fullmatch(path):
        return None
    official = bool(entry.get("is_official"))
    if official and "/" not in repo_name:
        url = f"https://hub.docker.com/_/{quote(repo_name)}"
    else:
        url = f"https://hub.docker.com/r/{quote(repo_name)}"
    return ImageSearchItem(
        source=source,
        source_name=source_name,
        registry="docker.io",
        repository=path,
        reference=f"docker.io/{path}",
        name=repo_name,
        description=_clean_text(
            entry.get(description_key) or entry.get("short_description") or entry.get("description")
        ),
        url=url,
        official=official,
        stars=_int_or_none(entry.get("star_count")),
        pulls=_int_or_none(entry.get("pull_count")),
        updated_at=str(entry["last_updated"]) if entry.get("last_updated") else None,
    )


# ── Docker Hub ────────────────────────────────────────────────


async def search_dockerhub(
    session: aiohttp.ClientSession,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> ProviderSearchResult:
    body = await _get_body(
        session,
        "https://hub.docker.com/v2/search/repositories/",
        params={"query": query, "page": str(page), "page_size": str(page_size)},
        headers={"Accept": "application/json"},
        timeout=timeout,
        provider_name="Docker Hub",
    )
    data = _load_json_body(body, "Docker Hub")
    raw_results = data.get("results")
    items: list[ImageSearchItem] = []
    seen: set[str] = set()
    if isinstance(raw_results, list):
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            item = _dockerhub_item(
                entry,
                source="dockerhub",
                source_name="Docker Hub",
                name_key="repo_name",
                description_key="short_description",
            )
            if item is None or item.reference in seen:
                continue
            seen.add(item.reference)
            items.append(item)

    total = _int_or_none(data.get("count"))
    has_more = bool(data.get("next")) or (total is not None and page * page_size < total)
    return ProviderSearchResult(items=items, total=total, has_more=has_more)


# ── Docker Search-compatible proxy endpoints ──────────────────


async def search_proxy_dockerhub(
    session: aiohttp.ClientSession,
    spec: SearchProviderSpec,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> ProviderSearchResult:
    """Search Docker Hub through a proxy's /v1/search endpoint (1ms, 轩辕...)."""
    host = spec.api_host
    if not host:
        raise ProviderError(f"{spec.name} 未配置搜索接口主机")
    body = await _get_body(
        session,
        f"{spec.api_scheme}://{host}/v1/search",
        params={"q": query, "n": str(page_size), "page": str(page)},
        headers={"Accept": "application/json"},
        timeout=timeout,
        provider_name=spec.name,
    )
    data = _load_json_body(body, spec.name)
    raw_results = data.get("results")
    items: list[ImageSearchItem] = []
    seen: set[str] = set()
    if isinstance(raw_results, list):
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            item = _dockerhub_item(
                entry,
                source=spec.id,
                source_name=spec.name,
                name_key="name",
                description_key="description",
            )
            if item is None or item.reference in seen:
                continue
            seen.add(item.reference)
            items.append(item)
    total = _int_or_none(
        data.get("num_results") if data.get("num_results") is not None else data.get("count")
    )
    num_pages = _int_or_none(data.get("num_pages"))
    if num_pages is not None:
        has_more = page < num_pages
    else:
        has_more = bool(data.get("next")) or (total is not None and page * page_size < total)
    return ProviderSearchResult(items=items, total=total, has_more=has_more)


# ── 渡渡鸟同步站 (docker.aityp.com public API) ───────────────


def _parse_aityp_source(value: str) -> tuple[str, str, str | None] | None:
    """Split an aityp `source` image reference, keeping supported upstreams."""
    text = value.strip()
    if not text:
        return None
    if "@" in text:
        text = text.split("@", 1)[0]
    parts = text.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0].lower() == "localhost"):
        registry = parts[0].lower()
        path_parts = parts[1:]
    else:
        registry = "docker.io"
        path_parts = parts
    if not path_parts:
        return None
    tag: str | None = None
    last = path_parts[-1]
    if ":" in last:
        repo, raw_tag = last.rsplit(":", 1)
        path_parts = [*path_parts[:-1], repo]
        tag = raw_tag if _TAG_VALUE_RE.fullmatch(raw_tag) else None
    path = "/".join(path_parts).lower()
    if registry == "docker.io" and "/" not in path:
        path = f"library/{path}"
    if registry not in _AITYP_ALLOWED_REGISTRIES or not _REPO_PATH_RE.fullmatch(path):
        return None
    return registry, path, tag


async def search_aityp(
    session: aiohttp.ClientSession,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> ProviderSearchResult:
    """Search docker.aityp.com's cached-image index (Docker Hub/GHCR/Quay)."""
    body = await _get_body(
        session,
        "https://docker.aityp.com/api/v1/image",
        params={"search": query, "site": "All", "platform": "All"},
        headers={"Accept": "application/json"},
        timeout=timeout,
        provider_name="渡渡鸟同步站",
    )
    data = _load_json_body(body, "渡渡鸟同步站")
    raw_results = data.get("results")
    groups: dict[str, dict[str, Any]] = {}
    if isinstance(raw_results, list):
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            parsed = _parse_aityp_source(str(entry.get("source") or ""))
            if parsed is None:
                continue
            registry, path, tag = parsed
            reference = f"{registry}/{path}"
            group = groups.get(reference)
            if group is None:
                group = {
                    "registry": registry,
                    "path": path,
                    "tags": [],
                    "tag_meta": {},
                    "first_meta": entry,
                }
                groups[reference] = group
            if tag is not None and tag not in group["tags"]:
                group["tags"].append(tag)
                group["tag_meta"].setdefault(tag, entry)

    grouped = list(groups.items())
    total = len(grouped)
    start = (page - 1) * page_size
    end = start + page_size
    items: list[ImageSearchItem] = []
    for reference, group in grouped[start:end]:
        tags: list[str] = group["tags"]
        chosen_tag = "latest" if "latest" in tags else (tags[0] if tags else None)
        meta = group["tag_meta"].get(chosen_tag, group["first_meta"]) if chosen_tag else group["first_meta"]
        description_parts = ["渡渡鸟同步缓存"]
        if meta.get("platform"):
            description_parts.append(str(meta["platform"]))
        if meta.get("size"):
            description_parts.append(str(meta["size"]))
        if len(tags) > 1:
            description_parts.append(f"{len(tags)} 个缓存标签")
        items.append(
            ImageSearchItem(
                source="aityp",
                source_name="渡渡鸟同步站",
                registry=group["registry"],
                repository=group["path"],
                reference=reference,
                name=group["path"],
                description=" · ".join(description_parts)[:240],
                url=f"https://docker.aityp.com/i/search?search={quote(reference, safe='')}",
                official=False,
                stars=None,
                pulls=None,
                updated_at=str(meta["createdAt"]) if meta.get("createdAt") else None,
                latest_tag=chosen_tag,
            )
        )
    return ProviderSearchResult(items=items, total=total, has_more=end < total)


# ── Quay.io ───────────────────────────────────────────────────


def _quay_path(entry: dict[str, Any]) -> str | None:
    namespace = entry.get("namespace")
    if isinstance(namespace, dict):
        namespace_name = namespace.get("name")
    elif isinstance(namespace, str):
        namespace_name = namespace
    else:
        namespace_name = None
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    name = name.strip().strip("/")
    if isinstance(namespace_name, str) and namespace_name.strip():
        path = f"{namespace_name.strip().strip('/')}/{name}"
    else:
        path = name
    path = path.lower()
    return path if _REPO_PATH_RE.fullmatch(path) else None


async def search_quay(
    session: aiohttp.ClientSession,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> ProviderSearchResult:
    body = await _get_body(
        session,
        "https://quay.io/api/v1/find/repositories",
        params={
            "query": query,
            "public": "true",
            "page": str(page),
            "page_size": str(page_size),
        },
        headers={"Accept": "application/json"},
        timeout=timeout,
        provider_name="Quay",
    )
    data = _load_json_body(body, "Quay")
    raw_results = data.get("results")
    if raw_results is None:
        # Backward-compatible with older Quay deployments / fixtures.
        raw_results = data.get("repositories")
    items: list[ImageSearchItem] = []
    seen: set[str] = set()
    if isinstance(raw_results, list):
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            path = _quay_path(entry)
            if not path or path in seen:
                continue
            seen.add(path)
            items.append(
                ImageSearchItem(
                    source="quay",
                    source_name="Quay.io",
                    registry="quay.io",
                    repository=path,
                    reference=f"quay.io/{path}",
                    name=path,
                    description=_clean_text(entry.get("description")),
                    url=f"https://quay.io/repository/{path}",
                    official=False,
                )
            )
    has_more = bool(data.get("has_additional") or data.get("has_more"))
    return ProviderSearchResult(items=items, total=_int_or_none(data.get("total")), has_more=has_more)


# ── GHCR (GitHub public package search) ───────────────────────


def _parse_ghcr_html(body: bytes) -> dict[str, Any]:
    text = body.decode("utf-8", errors="replace")
    match = _GH_EMBEDDED_RE.search(text)
    if not match:
        raise ProviderError("GitHub 搜索页面结构异常，无法解析包搜索结果")
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ProviderError("GitHub 搜索页面数据不是有效 JSON") from exc
    if not isinstance(data, dict):
        raise ProviderError("GitHub 搜索页面数据格式异常")
    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise ProviderError("GitHub 搜索页面缺少 payload")
    route = payload.get("blackbirdSearchRoute")
    if not isinstance(route, dict):
        raise ProviderError("GitHub 搜索页面缺少包搜索结果")
    return route


async def search_ghcr(
    session: aiohttp.ClientSession,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> ProviderSearchResult:
    body = await _get_body(
        session,
        "https://github.com/search",
        params={"q": query, "type": "registrypackages", "p": str(page)},
        headers={"Accept": "text/html,application/xhtml+xml"},
        timeout=timeout,
        provider_name="GHCR",
    )
    route = _parse_ghcr_html(body)
    raw_results = route.get("results")
    items: list[ImageSearchItem] = []
    seen: set[str] = set()
    if isinstance(raw_results, list):
        for entry in raw_results:
            if not isinstance(entry, dict):
                continue
            source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
            package_type = str(source.get("package_type") or "").lower()
            if package_type != "container":
                continue
            namespace = str(source.get("namespace") or "").strip().strip("/").lower()
            name = str(source.get("name") or entry.get("name") or "").strip().strip("/").lower()
            if not name:
                continue
            path = f"{namespace}/{name}" if namespace else name
            if not _REPO_PATH_RE.fullmatch(path) or path in seen:
                continue
            seen.add(path)

            latest_tag: str | None = None
            versions = source.get("versions")
            if isinstance(versions, list):
                dict_versions = [v for v in versions if isinstance(v, dict)]
                latest = next((v for v in dict_versions if v.get("latest")), None)
                chosen = latest or (dict_versions[0] if dict_versions else None)
                if chosen and isinstance(chosen.get("version"), str):
                    latest_tag = chosen["version"]

            package_url = entry.get("package_url")
            url = (
                f"https://github.com{package_url}"
                if isinstance(package_url, str) and package_url.startswith("/")
                else ""
            )
            items.append(
                ImageSearchItem(
                    source="ghcr",
                    source_name="GHCR",
                    registry="ghcr.io",
                    repository=path,
                    reference=f"ghcr.io/{path}",
                    name=path,
                    description=_clean_text(source.get("summary") or entry.get("summary")),
                    url=url,
                    official=False,
                    stars=None,
                    pulls=_int_or_none(source.get("downloads") if source.get("downloads") is not None else entry.get("downloads")),
                    updated_at=(
                        str(source.get("updated_at"))
                        if source.get("updated_at")
                        else (str(entry.get("updated_at")) if entry.get("updated_at") else None)
                    ),
                    latest_tag=latest_tag,
                )
            )

    total = _int_or_none(route.get("result_count"))
    page_count = _int_or_none(route.get("page_count"))
    has_more = page < page_count if page_count is not None else False
    return ProviderSearchResult(items=items, total=total, has_more=has_more)


# ── Custom Registry v2 catalogs ───────────────────────────────


def _custom_endpoint(spec: SearchProviderSpec) -> RegistryEndpoint:
    custom = spec.custom
    assert custom is not None
    return RegistryEndpoint(
        id=spec.registry,
        name=spec.name,
        kind="upstream",
        registry=custom.registry,
        probe_host=custom.registry,
        upstream=spec.id,
        scheme=custom.scheme,
        tls_verify=settings.IMAGE_SEARCH_TLS_VERIFY and custom.tls_verify,
        description=custom.description,
    )


async def _catalog_for(
    session: aiohttp.ClientSession,
    spec: SearchProviderSpec,
    timeout: float,
) -> list[str]:
    key = f"{spec.id}|{spec.registry}|{spec.custom.scheme if spec.custom else 'https'}"
    now = time.monotonic()
    cached = _catalog_cache.get(key)
    if cached and now - cached[0] < _CATALOG_TTL_SECONDS:
        return cached[1]
    try:
        repositories = await fetch_catalog(session, _custom_endpoint(spec), timeout)
    except RegistryAccessError as exc:
        raise ProviderError(exc.message) from exc
    _catalog_cache[key] = (now, repositories)
    return repositories


def clear_search_caches() -> None:
    """Clear provider caches (used by tests and after configuration changes)."""
    _catalog_cache.clear()


async def search_custom_registry(
    session: aiohttp.ClientSession,
    spec: SearchProviderSpec,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> ProviderSearchResult:
    repositories = await _catalog_for(session, spec, timeout)
    tokens = [token for token in query.lower().split() if token]
    if not tokens:
        matches = list(repositories)
    else:
        matches = [repo for repo in repositories if all(token in repo.lower() for token in tokens)]

    lowered_query = query.strip().lower()

    def rank(repo: str) -> tuple[int, int, str]:
        lowered = repo.lower()
        tail = lowered.rsplit("/", 1)[-1]
        if lowered == lowered_query or lowered == f"library/{lowered_query}":
            return (0, len(lowered), lowered)
        if tail == lowered_query:
            return (1, len(lowered), lowered)
        if lowered.startswith(lowered_query):
            return (2, len(lowered), lowered)
        return (3, len(lowered), lowered)

    matches.sort(key=rank)
    total = len(matches)
    start = (page - 1) * page_size
    end = start + page_size
    page_items = matches[start:end]
    items = [
        ImageSearchItem(
            source=spec.id,
            source_name=spec.name,
            registry=spec.registry,
            repository=repo,
            reference=f"{spec.registry}/{repo}",
            name=repo,
            description="",
            url="",
            official=False,
        )
        for repo in page_items
    ]
    return ProviderSearchResult(items=items, total=total, has_more=end < total)


# ── Docker Hub tag metadata ──────────────────────────────────


async def _fetch_dockerhub_tag_page(
    session: aiohttp.ClientSession,
    repository: str,
    page: int,
    timeout: float,
) -> tuple[list[str], int | None, bool]:
    body = await _get_body(
        session,
        f"https://hub.docker.com/v2/repositories/{quote(repository, safe='/')}/tags",
        params={
            "page_size": str(DOCKERHUB_TAG_PAGE_SIZE),
            "ordering": "last_updated",
            "page": str(page),
        },
        headers={"Accept": "application/json"},
        timeout=timeout,
        provider_name="Docker Hub",
    )
    data = _load_json_body(body, "Docker Hub")
    raw_results = data.get("results")
    tags: list[str] = []
    if isinstance(raw_results, list):
        for entry in raw_results:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                name = entry["name"]
                if _TAG_VALUE_RE.fullmatch(name):
                    tags.append(name)
    return tags, _int_or_none(data.get("count")), bool(data.get("next"))


async def fetch_dockerhub_tags(
    session: aiohttp.ClientSession,
    repository: str,
    timeout: float,
) -> tuple[list[str], bool]:
    """Return all tags from Docker Hub's public repository tags API.

    The Registry v2 /tags/list endpoint is alphabetical and caps a page at 200
    entries, so for large official images it does not include recent tags or
    ``latest``. Docker Hub's own tags API is ordered by last_updated and is
    paginated here until every tag is collected (or ``MAX_IMAGE_TAGS`` safety
    cap is reached). Only then is ``truncated`` true.
    """
    first_tags, count, has_next = await _fetch_dockerhub_tag_page(
        session, repository, 1, timeout
    )
    all_tags: list[str] = []
    seen: set[str] = set()

    def add(tags: list[str]) -> None:
        for tag in tags:
            if tag not in seen:
                seen.add(tag)
                all_tags.append(tag)

    add(first_tags)
    max_pages = max(1, math.ceil(MAX_IMAGE_TAGS / DOCKERHUB_TAG_PAGE_SIZE))
    next_exists = has_next

    if has_next:
        if count is not None:
            total_pages = min(
                max(1, math.ceil(min(count, MAX_IMAGE_TAGS) / DOCKERHUB_TAG_PAGE_SIZE)),
                max_pages,
            )
            if total_pages > 1:
                semaphore = asyncio.Semaphore(DOCKERHUB_TAG_CONCURRENCY)

                async def load(page: int):
                    async with semaphore:
                        return await _fetch_dockerhub_tag_page(
                            session, repository, page, timeout
                        )

                results = await asyncio.gather(
                    *(load(page) for page in range(2, total_pages + 1)),
                    return_exceptions=True,
                )
                for page, result in enumerate(results, start=2):
                    if isinstance(result, BaseException):
                        raise ProviderError(
                            f"Docker Hub 标签分页拉取失败（第 {page} 页）：{result}"
                        ) from result
                    add(result[0])
        else:
            # Older deployments may omit `count`: walk next links sequentially.
            page = 2
            while has_next and page <= max_pages:
                tags, _, has_next = await _fetch_dockerhub_tag_page(
                    session, repository, page, timeout
                )
                add(tags)
                page += 1
            next_exists = has_next

    if not all_tags:
        raise ProviderError("Docker Hub 标签接口未返回任何标签")
    if len(all_tags) > MAX_IMAGE_TAGS:
        all_tags = all_tags[:MAX_IMAGE_TAGS]
    truncated = count > MAX_IMAGE_TAGS if count is not None else next_exists
    return all_tags, truncated


# ── Dispatch ──────────────────────────────────────────────────


async def search_with_provider(
    session: aiohttp.ClientSession,
    spec: SearchProviderSpec,
    query: str,
    page: int,
    page_size: int,
    timeout: float,
) -> ProviderSearchResult:
    if spec.kind == "dockerhub":
        return await search_dockerhub(session, query, page, page_size, timeout)
    if spec.kind == "quay":
        return await search_quay(session, query, page, page_size, timeout)
    if spec.kind == "ghcr":
        return await search_ghcr(session, query, page, page_size, timeout)
    if spec.kind == "proxy":
        return await search_proxy_dockerhub(session, spec, query, page, page_size, timeout)
    if spec.kind == "aityp":
        return await search_aityp(session, query, page, page_size, timeout)
    if spec.kind == "registry":
        return await search_custom_registry(session, spec, query, page, page_size, timeout)
    raise ProviderError(f"Unsupported search provider kind: {spec.kind}")
