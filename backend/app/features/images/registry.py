"""Container registry reference parsing and Registry v2 HTTP helpers.

Used by image search for tag listing and manifest reachability checks. Only
configured registries/mirrors are ever contacted: an API caller cannot supply
an arbitrary probe URL.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit

import aiohttp

from app.config import settings
from app.core.errors import MirrorXError
from app.features.images.config import (
    MAX_IMAGE_TAGS,
    MirrorSpec,
    SearchProviderSpec,
    get_known_providers,
    get_mirrors,
)
from app.features.images.schemas import ImageLocationInfo

logger = logging.getLogger(__name__)

BUILTIN_REGISTRY_BY_UPSTREAM = {
    "dockerhub": "docker.io",
    "quay": "quay.io",
    "ghcr": "ghcr.io",
}

DOCKER_HUB_HOST_ALIASES = {
    "docker.io",
    "index.docker.io",
    "registry-1.docker.io",
}
DOCKER_HUB_PROBE_HOST = "registry-1.docker.io"

# OCI repository name grammar (lowercase path components separated by '/').
_REPO_PATH_RE = re.compile(
    r"^[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*"
    r"(?:/[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*)*$"
)
_TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$")

MANIFEST_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)
_USER_AGENT = f"MirrorX/{settings.APP_VERSION} (image-search)"
_MAX_REPO_PATH = 255


# ── Errors ─────────────────────────────────────────────────────


def _reference_error(message: str, details: dict[str, Any] | None = None) -> MirrorXError:
    return MirrorXError(message, "INVALID_IMAGE_REFERENCE", 400, details)


def _tag_error(message: str, details: dict[str, Any] | None = None) -> MirrorXError:
    return MirrorXError(message, "INVALID_IMAGE_TAG", 400, details)


def _unsupported_registry_error(registry: str, allowed: list[str]) -> MirrorXError:
    return MirrorXError(
        f"Registry '{registry}' is not enabled for image search. "
        f"Supported registries: {', '.join(allowed)}",
        "UNSUPPORTED_IMAGE_REGISTRY",
        400,
        {"registry": registry, "supported": allowed},
    )


class RegistryAccessError(Exception):
    """A registry/token request failed in a way the caller can classify."""

    def __init__(self, message: str, *, status: int | None = None, unavailable: bool = False):
        self.message = message
        self.status = status
        self.unavailable = unavailable
        super().__init__(message)


# ── Reference and endpoint models ──────────────────────────────


@dataclass(frozen=True)
class ResolvedReference:
    """A user-supplied image reference normalized to a canonical upstream repo."""

    reference: str  # canonical repository reference, no tag
    registry: str  # canonical upstream registry host
    path: str  # repository path (Docker Hub official images use library/)
    upstream: str  # provider id: dockerhub | quay | ghcr | registry-<id>
    kind: str  # dockerhub | quay | ghcr | registry
    tag: Optional[str] = None


@dataclass(frozen=True)
class RegistryEndpoint:
    """A concrete registry location (origin or mirror) to contact."""

    id: str
    name: str
    kind: str  # upstream | mirror
    registry: str  # host used in image references
    probe_host: str  # host used for HTTP requests (differs for Docker Hub direct)
    upstream: str
    scheme: str = "https"
    tls_verify: bool = True
    prefix: str = ""
    auto_select: bool = True
    description: str = ""

    @property
    def base_url(self) -> str:
        return f"{self.scheme}://{self.probe_host}"

    def repo_path(self, path: str) -> str:
        """Repository path as exposed by this location (includes mirror prefix)."""
        return f"{self.prefix}/{path}" if self.prefix else path

    def image_ref(self, path: str, tag: str | None = None) -> str:
        ref = f"{self.registry}/{self.repo_path(path)}"
        return f"{ref}:{tag}" if tag else ref

    def location_info(self, path: str, tag: str | None = None) -> ImageLocationInfo:
        return ImageLocationInfo(
            id=self.id,
            name=self.name,
            kind=self.kind,  # type: ignore[arg-type]
            registry=self.registry,
            upstream=self.upstream,
            image=self.image_ref(path, tag),
        )


def validate_tag(tag: str) -> str:
    """Validate and return a container image tag."""
    candidate = (tag or "").strip()
    if not _TAG_RE.fullmatch(candidate):
        raise _tag_error(
            f"Invalid image tag '{tag}'. Tags may contain letters, digits, '_', '.', '-' "
            "and must start with a letter, digit or underscore (max 128 chars).",
            {"tag": tag},
        )
    return candidate


def resolve_reference(raw: str) -> ResolvedReference:
    """Normalize a reference and resolve its upstream provider.

    Accepts Docker Hub short names (`nginx`, `nginx:1.27`), full references
    (`docker.io/library/nginx:latest`), and references using a configured
    mirror host (`docker.1ms.run/library/nginx`). Only registries enabled in
    configuration are accepted.
    """
    original = (raw or "").strip()
    if not original:
        raise _reference_error("Image reference is required")
    candidate = original
    if candidate.lower().startswith("docker://"):
        candidate = candidate[len("docker://"):]
    candidate = candidate.strip("/")
    if not candidate or any(ch.isspace() for ch in candidate):
        raise _reference_error(f"Invalid image reference: '{original}'", {"reference": original})
    if "@" in candidate:
        raise _reference_error(
            "Digest references are not supported here; pass a repository and tag instead.",
            {"reference": original},
       )
    if "://" in candidate:
        raise _reference_error(
            "Pass a registry reference without a URL scheme (e.g. docker.io/library/nginx).",
            {"reference": original},
        )

    parts = candidate.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0].lower() == "localhost"):
        raw_host = parts[0].lower()
        path_parts = parts[1:]
    else:
        raw_host = "docker.io"
        path_parts = parts

    if not path_parts:
        raise _reference_error(f"Invalid image reference: '{original}'", {"reference": original})

    # Split an optional :tag from the last path component.
    tag: str | None = None
    last = path_parts[-1]
    if ":" in last:
        repo_name, raw_tag = last.rsplit(":", 1)
        path_parts = [*path_parts[:-1], repo_name]
        tag = validate_tag(raw_tag)

    path = "/".join(path_parts).lower()
    if len(path) > _MAX_REPO_PATH or not _REPO_PATH_RE.fullmatch(path):
        raise _reference_error(
            f"Invalid repository path in image reference: '{original}'. "
            "Repository paths must be lowercase and use valid Docker repository components.",
            {"reference": original},
        )

    providers = {spec.id: spec for spec in get_known_providers()}
    mirrors = get_mirrors()
    allowed = [
        "docker.io",
        "quay.io",
        "ghcr.io",
        *[spec.registry for spec in providers.values() if spec.kind == "registry"],
    ]

    if raw_host in DOCKER_HUB_HOST_ALIASES:
        upstream, kind, registry = "dockerhub", "dockerhub", "docker.io"
    elif raw_host == "quay.io":
        upstream, kind, registry = "quay", "quay", "quay.io"
    elif raw_host == "ghcr.io":
        upstream, kind, registry = "ghcr", "ghcr", "ghcr.io"
    else:
        custom = next(
            (spec for spec in providers.values() if spec.kind == "registry" and spec.registry == raw_host),
            None,
        )
        if custom is not None:
            upstream, kind, registry = custom.id, "registry", custom.registry
        else:
            mirror = next((m for m in mirrors if m.registry == raw_host), None)
            if mirror is None:
                raise _unsupported_registry_error(raw_host, allowed)
            upstream = mirror.upstream
            kind = mirror.upstream
            registry = BUILTIN_REGISTRY_BY_UPSTREAM[mirror.upstream]

    if upstream == "dockerhub" and "/" not in path:
        # Docker Hub official images live under the implicit library/ namespace.
        path = f"library/{path}"

    return ResolvedReference(
        reference=f"{registry}/{path}",
        registry=registry,
        path=path,
        upstream=upstream,
        kind=kind,
        tag=tag,
    )


def build_locations(resolved: ResolvedReference) -> list[RegistryEndpoint]:
    """Return the canonical origin first, then configured mirrors for it."""
    providers = {spec.id: spec for spec in get_known_providers()}
    provider = providers.get(resolved.upstream)
    if provider is None:
        raise _unsupported_registry_error(resolved.registry, [])

    if provider.kind == "registry" and provider.custom is not None:
        custom = provider.custom
        direct = RegistryEndpoint(
            id=custom.registry,
            name=f"{custom.name} 官方",
            kind="upstream",
            registry=custom.registry,
            probe_host=custom.registry,
            upstream=provider.id,
            scheme=custom.scheme,
            tls_verify=settings.IMAGE_SEARCH_TLS_VERIFY and custom.tls_verify,
            description=custom.description,
        )
    else:
        direct = RegistryEndpoint(
            id=resolved.registry,
            name={
                "dockerhub": "Docker Hub 官方",
                "quay": "Quay.io 官方",
                "ghcr": "GHCR 官方",
            }.get(resolved.upstream, f"{resolved.registry} 官方"),
            kind="upstream",
            registry=resolved.registry,
            probe_host=DOCKER_HUB_PROBE_HOST if resolved.upstream == "dockerhub" else resolved.registry,
            upstream=resolved.upstream,
            tls_verify=settings.IMAGE_SEARCH_TLS_VERIFY,
            description=provider.description,
        )

    locations = [direct]
    if resolved.upstream in BUILTIN_REGISTRY_BY_UPSTREAM:
        for mirror in get_mirrors():
            if mirror.upstream != resolved.upstream:
                continue
            locations.append(_mirror_endpoint(mirror))
    return locations


def _mirror_endpoint(mirror: MirrorSpec) -> RegistryEndpoint:
    return RegistryEndpoint(
        id=mirror.id,
        name=mirror.name,
        kind="mirror",
        registry=mirror.registry,
        probe_host=mirror.registry,
        upstream=mirror.upstream,
        scheme=mirror.scheme,
        tls_verify=settings.IMAGE_SEARCH_TLS_VERIFY,
        prefix=mirror.prefix,
        auto_select=mirror.auto_select,
        description=mirror.description,
    )


def find_location(resolved: ResolvedReference, source_id: str | None) -> RegistryEndpoint:
    """Select one location by id; unknown ids raise a 400 domain error."""
    locations = build_locations(resolved)
    if not source_id:
        return locations[0]
    wanted = source_id.strip()
    for location in locations:
        if location.id == wanted:
            return location
    raise MirrorXError(
        f"Image source '{source_id}' is not available for {resolved.reference}. "
        f"Choose one of: {', '.join(loc.id for loc in locations)}",
        "INVALID_IMAGE_SOURCE",
        400,
        {"source": source_id, "available_sources": [loc.id for loc in locations]},
    )


def get_directory_provider_spec(provider_id: str) -> SearchProviderSpec | None:
    return next((spec for spec in get_known_providers() if spec.id == provider_id), None)


# ── Auth-file credentials ──────────────────────────────────────


def _read_credentials(registry: str) -> tuple[str, str] | None:
    """Read username/password for a registry from the skopeo auth file."""
    authfile = settings.REGISTRY_AUTH_FILE
    if not authfile or not os.path.isfile(authfile):
        return None
    try:
        with open(authfile, encoding="utf-8") as handle:
            data = json.load(handle)
        auths = data.get("auths") if isinstance(data, dict) else None
        if not isinstance(auths, dict):
            return None
        entry = None
        for key in (
            registry,
            f"https://{registry}",
            f"http://{registry}",
            f"{registry}/v2",
            f"https://{registry}/v2",
            f"https://{registry}/v1/",
            f"{registry}/v1/",
        ):
            value = auths.get(key)
            if isinstance(value, dict):
                entry = value
                break
        if entry is None:
            return None
        username = entry.get("username")
        password = entry.get("password")
        if isinstance(username, str) and isinstance(password, str):
            return username, password
        encoded = entry.get("auth")
        if not isinstance(encoded, str) or not encoded:
            return None
        decoded = base64.b64decode(encoded).decode("utf-8")
        if ":" not in decoded:
            return None
        user, secret = decoded.split(":", 1)
        return user, secret
    except Exception:
        logger.warning("Failed to read credentials for %s from %s", registry, authfile, exc_info=True)
        return None


def _basic_auth(registry: str) -> tuple[str | None, str | None]:
    credentials = _read_credentials(registry)
    if not credentials:
        return None, None
    username, password = credentials
    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}", username


# ── HTTP and token negotiation ────────────────────────────────


@dataclass
class HttpResult:
    status: int
    headers: Mapping[str, str]
    body: bytes


def _header(headers: Mapping[str, str], name: str) -> str:
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value
    return ""


def _parse_challenge(header_value: str) -> dict[str, str]:
    """Parse a WWW-Authenticate Bearer challenge into key/value pairs."""
    if not header_value or not header_value.lower().startswith("bearer "):
        return {}
    rest = header_value[len("bearer "):]
    params: dict[str, str] = {}
    for match in re.finditer(r'([A-Za-z_][\w-]*)=(?:"([^"]*)"|([^,\s]+))', rest):
        params[match.group(1).lower()] = match.group(2) if match.group(2) is not None else match.group(3)
    return params


def _short_error(exc: BaseException, limit: int = 180) -> str:
    text = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return text[:limit]


def _status_message(result: HttpResult, context: str) -> str:
    if result.status in (401, 403):
        return f"{context}: 需要认证或无权限访问（HTTP {result.status}）"
    if result.status == 404:
        return f"{context}: 不存在（HTTP 404）"
    if result.status == 429:
        return f"{context}: 镜像源限流（HTTP 429）"
    return f"{context}: 镜像源返回 HTTP {result.status}"


async def _fetch_token(
    session: aiohttp.ClientSession,
    endpoint: RegistryEndpoint,
    challenge: dict[str, str],
    default_scope: str,
    auth_header: str | None,
    account: str | None,
) -> str:
    realm = challenge.get("realm")
    if not realm:
        raise RegistryAccessError("Registry Bearer challenge has no realm", status=401, unavailable=True)
    params: dict[str, str] = {}
    if challenge.get("service"):
        params["service"] = challenge["service"]
    scope = challenge.get("scope") or default_scope
    if scope:
        params["scope"] = scope
    if account:
        params["account"] = account
    headers = {"Accept": "application/json", "User-Agent": _USER_AGENT}
    if auth_header:
        headers["Authorization"] = auth_header

    try:
        async with session.get(
            realm,
            params=params,
            headers=headers,
            ssl=endpoint.tls_verify,
            allow_redirects=True,
        ) as response:
            body = await response.read()
            status = response.status
    except asyncio.TimeoutError:
        raise RegistryAccessError("获取 Registry token 超时", status=None, unavailable=False) from None
    except (aiohttp.ClientError, OSError) as exc:
        raise RegistryAccessError(f"获取 Registry token 失败：{_short_error(exc)}") from exc

    if status != 200:
        raise RegistryAccessError(
            f"获取 Registry token 失败（HTTP {status}）",
            status=status,
            unavailable=status in (401, 403),
        )
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryAccessError("Registry token 响应不是有效 JSON") from exc
    token = data.get("token") or data.get("access_token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        raise RegistryAccessError("Registry token 响应缺少 token 字段")
    return token


async def _request_with_auth(
    session: aiohttp.ClientSession,
    endpoint: RegistryEndpoint,
    method: str,
    url: str,
    *,
    path: str,
    scope: str | None = None,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, str] | None = None,
) -> HttpResult:
    request_headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    request_headers.update(headers or {})
    basic_header, account = _basic_auth(endpoint.registry)
    initial = dict(request_headers)
    if basic_header:
        initial["Authorization"] = basic_header

    async def send(sent_headers: Mapping[str, str]) -> HttpResult:
        async with session.request(
            method,
            url,
            headers=dict(sent_headers),
            params=dict(params) if params else None,
            ssl=endpoint.tls_verify,
            allow_redirects=True,
        ) as response:
            body = b"" if method.upper() == "HEAD" else await response.read()
            return HttpResult(status=response.status, headers=dict(response.headers), body=body)

    result = await send(initial)
    if result.status != 401:
        return result

    challenge_header = _header(result.headers, "WWW-Authenticate")
    challenge = _parse_challenge(challenge_header)
    if not challenge:
        return result
    default_scope = scope or (f"repository:{path}:pull" if path else "registry:catalog:*")
    token = await _fetch_token(session, endpoint, challenge, default_scope, basic_header, account)
    retry_headers = dict(request_headers)
    retry_headers["Authorization"] = f"Bearer {token}"
    return await send(retry_headers)


# ── Tags listing ──────────────────────────────────────────────


def _parse_tags_payload(result: HttpResult) -> list[str]:
    """Extract one page of tags; an empty page is allowed (pagination)."""
    try:
        data = json.loads(result.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryAccessError("Registry 标签响应不是有效 JSON") from exc
    if not isinstance(data, dict):
        raise RegistryAccessError("Registry 标签响应格式异常")
    tags = data.get("tags")
    if not isinstance(tags, list):
        tags = []
    cleaned = [tag for tag in tags if isinstance(tag, str) and _TAG_RE.fullmatch(tag)]
    if str(data.get("name") or "").lower() == "disable-list-tags":
        raise RegistryAccessError("该镜像源不支持标签列表（disable-list-tags）")
    return cleaned


async def fetch_tags(
    session: aiohttp.ClientSession,
    endpoint: RegistryEndpoint,
    path: str,
    timeout: float,
    *,
    page_size: int = 1000,
    max_pages: int = 10,
    max_tags: int = MAX_IMAGE_TAGS,
) -> tuple[list[str], bool]:
    """Return (all_tags, truncated) from one registry location.

    Follows Registry v2 Link pagination (same-origin only) up to ``max_pages``.
    ``truncated`` is true only when the safety page cap was reached and the
    registry still advertises another page. Raises RegistryAccessError with a
    user-readable reason; callers can fall back to another mirror when a proxy
    disables /tags/list.
    """
    base = endpoint.base_url
    api_path = endpoint.repo_path(path)
    url: str | None = f"{base}/v2/{api_path}/tags/list"
    params: dict[str, str] | None = {"n": str(page_size)}
    tags: list[str] = []
    seen: set[str] = set()
    seen_urls: set[str] = set()
    next_url: str | None = None
    pages = 0
    reached_cap = False

    while url is not None and pages < max_pages and url not in seen_urls:
        seen_urls.add(url)
        pages += 1
        try:
            async with asyncio.timeout(timeout):
                result = await _request_with_auth(
                    session,
                    endpoint,
                    "GET",
                    url,
                    path=api_path,
                    headers={"Accept": "application/json"},
                    params=params,
                )
        except RegistryAccessError:
            raise
        except TimeoutError:
            raise RegistryAccessError("请求标签列表超时") from None
        except (aiohttp.ClientError, OSError) as exc:
            raise RegistryAccessError(f"网络错误：{_short_error(exc)}") from exc

        if result.status != 200:
            raise RegistryAccessError(
                _status_message(result, "获取标签列表失败"),
                status=result.status,
                unavailable=result.status in (401, 403, 404, 429),
            )
        for tag in _parse_tags_payload(result):
            if tag not in seen:
                if len(tags) >= max_tags:
                    reached_cap = True
                    break
                seen.add(tag)
                tags.append(tag)
        if reached_cap:
            break
        next_url = _next_link(_header(result.headers, "Link"), url)
        if next_url and not _same_origin(next_url, base):
            next_url = None
        if next_url:
            next_url = _with_path_prefix(next_url, endpoint.prefix)
        url = next_url
        params = None

    if not tags:
        raise RegistryAccessError("该镜像源未返回任何标签")
    truncated = reached_cap or next_url is not None
    return tags, truncated


# ── Manifest availability ──────────────────────────────────────


@dataclass(frozen=True)
class ManifestCheck:
    available: Optional[bool]
    status: str  # available | unavailable | error
    digest: Optional[str] = None
    error: Optional[str] = None


def _is_valid_manifest_body(body: bytes) -> bool:
    """Return whether a manifest response is a JSON manifest / image index.

    Some proxies answer successful HTTP requests with an HTML block/challenge
    page (``invalid character '<'`` in skopeo). Availability must not mark such
    a source as usable; only a JSON manifest or index is accepted.
    """
    if not body or len(body) > 16 * 1024 * 1024:
        return False
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    return (
        isinstance(payload.get("manifests"), list)
        or isinstance(payload.get("layers"), list)
        or isinstance(payload.get("fsLayers"), list)
    )


async def check_manifest(
    session: aiohttp.ClientSession,
    endpoint: RegistryEndpoint,
    path: str,
    tag: str,
    timeout: float,
) -> ManifestCheck:
    """Check that ``tag`` resolves to a valid JSON manifest on one location.

    Uses GET (not HEAD) and validates the response body, so HTML/error pages
    returned with HTTP 200 by a broken proxy are never reported as available.
    """
    api_path = endpoint.repo_path(path)
    url = f"{endpoint.base_url}/v2/{api_path}/manifests/{tag}"
    headers = {"Accept": MANIFEST_ACCEPT}
    try:
        async with asyncio.timeout(timeout):
            result = await _request_with_auth(
                session,
                endpoint,
                "GET",
                url,
                path=api_path,
                headers=headers,
            )
    except RegistryAccessError as exc:
        return ManifestCheck(
            available=False if exc.unavailable else None,
            status="unavailable" if exc.unavailable else "error",
            error=exc.message,
        )
    except TimeoutError:
        return ManifestCheck(available=None, status="error", error="请求超时")
    except (aiohttp.ClientError, OSError) as exc:
        return ManifestCheck(available=None, status="error", error=f"网络错误：{_short_error(exc)}")

    if 200 <= result.status < 300:
        if not _is_valid_manifest_body(result.body):
            content_type = _header(result.headers, "Content-Type") or "unknown"
            return ManifestCheck(
                available=None,
                status="error",
                error=(
                    "镜像源返回了无效的 manifest 响应（不是有效的 JSON，"
                    f"Content-Type: {content_type}）"
                ),
            )
        return ManifestCheck(
            available=True,
            status="available",
            digest=_header(result.headers, "Docker-Content-Digest") or None,
        )
    if result.status in (401, 403):
        return ManifestCheck(available=False, status="unavailable", error="需要认证或无权限访问")
    if result.status == 404:
        return ManifestCheck(available=False, status="unavailable", error="镜像或标签不存在")
    if result.status == 429:
        return ManifestCheck(available=False, status="unavailable", error="镜像源限流（HTTP 429）")
    if 400 <= result.status < 500:
        return ManifestCheck(available=False, status="unavailable", error=f"镜像源返回 HTTP {result.status}")
    return ManifestCheck(available=None, status="error", error=f"镜像源返回 HTTP {result.status}")


# ── Registry v2 catalog (custom searchable registries) ────────


def _next_link(link_header: str, current_url: str) -> str | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        match = re.search(r'<([^>]+)>\s*;\s*rel="?next"?', part.strip())
        if match:
            return urljoin(current_url, match.group(1))
    return None


def _with_path_prefix(url: str, prefix: str) -> str:
    """Ensure a proxy's pagination Link keeps the configured path prefix.

    Path-prefix proxies such as gh-proxy.org/docker may return a Registry v2
    Link relative to the upstream root (``/v2/library/nginx/tags/list``), which
    would 404 if followed as-is. Re-inject the mirror prefix after ``/v2/``.
    """
    if not prefix:
        return url
    parts = urlsplit(url)
    if parts.path.startswith(f"/v2/{prefix}/"):
        return url
    if not parts.path.startswith("/v2/"):
        return url
    new_path = f"/v2/{prefix}/{parts.path[len('/v2/'):]}"
    return urlunsplit((parts.scheme, parts.netloc, new_path, parts.query, parts.fragment))


def _same_origin(url: str, base_url: str) -> bool:
    left, right = urlsplit(url), urlsplit(base_url)
    return left.scheme == right.scheme and left.netloc == right.netloc


async def fetch_catalog(
    session: aiohttp.ClientSession,
    endpoint: RegistryEndpoint,
    timeout: float,
    *,
    page_size: int = 1000,
    max_pages: int = 20,
) -> list[str]:
    """List repositories on a configured Registry v2 via /v2/_catalog."""
    base = endpoint.base_url
    url: str | None = f"{base}/v2/_catalog"
    params: dict[str, str] | None = {"n": str(page_size)}
    repositories: list[str] = []
    seen_urls: set[str] = set()

    for _ in range(max_pages):
        if not url or url in seen_urls:
            break
        seen_urls.add(url)
        try:
            async with asyncio.timeout(timeout):
                result = await _request_with_auth(
                    session,
                    endpoint,
                    "GET",
                    url,
                    path="",
                    scope="registry:catalog:*",
                    params=params,
                )
        except RegistryAccessError as exc:
            raise RegistryAccessError(exc.message, status=exc.status, unavailable=exc.unavailable) from exc
        except TimeoutError:
            raise RegistryAccessError("请求 /_catalog 超时") from None
        except (aiohttp.ClientError, OSError) as exc:
            raise RegistryAccessError(f"请求 /_catalog 失败：{_short_error(exc)}") from exc

        if result.status in (401, 403):
            raise RegistryAccessError(
                "该 Registry 不允许匿名或当前凭据访问 /_catalog；"
                "请检查 REGISTRY_AUTH_FILE 或改用镜像同步任务。",
                status=result.status,
                unavailable=True,
            )
        if result.status == 404:
            raise RegistryAccessError(
                "该 Registry 未启用 /_catalog 目录接口，无法作为搜索源",
                status=404,
                unavailable=True,
            )
        if result.status != 200:
            raise RegistryAccessError(
                _status_message(result, "读取 Registry 目录失败"),
                status=result.status,
                unavailable=result.status in (400, 404, 429),
            )
        try:
            data = json.loads(result.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryAccessError("Registry /_catalog 响应不是有效 JSON") from exc
        raw_repos = data.get("repositories") if isinstance(data, dict) else None
        if isinstance(raw_repos, list):
            repositories.extend(
                repo for repo in raw_repos if isinstance(repo, str) and _REPO_PATH_RE.fullmatch(repo)
            )
        next_url = _next_link(_header(result.headers, "Link"), url)
        if not next_url or not _same_origin(next_url, base):
            break
        url, params = next_url, None

    return repositories
