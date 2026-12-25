"""Live Registry v2 catalog discovery for the read-only Registry browser.

Only registry hosts that MirrorX already knows about are ever contacted:
configured ``MANAGED_REGISTRIES`` and hosts referenced by sync tasks / offline
bundles.  The client implements the two read-only Registry HTTP API v2
endpoints used for browsing:

* ``GET /v2/_catalog`` (paginated, bounded number of repositories)
* ``GET /v2/<repository>/tags/list`` (paginated, bounded tags per repository)

Authentication is read from the same docker-style ``auth.json`` used by
skopeo (``REGISTRY_AUTH_FILE``): Basic credentials on the first request, and a
single Bearer token exchange when the registry answers ``401`` with a
``WWW-Authenticate: Bearer realm=...,service=...,scope=...`` challenge.
Credentials, Authorization headers and tokens are never included in error
messages or logs.

Transport: HTTPS is attempted first (certificate verification controlled by
``REGISTRY_CATALOG_TLS_VERIFY``).  When the HTTPS attempt fails at the
transport level (TLS handshake/SSL error, connection error, protocol error
against a plain-HTTP port) it falls back to ``http://`` so a local
``registry:2`` on ``localhost:5000`` works out of the box.  Credentials
(Basic or a Bearer token) are only sent over plain HTTP to loopback /
private-network / local hostnames, or when ``REGISTRY_CATALOG_INSECURE=true``
explicitly opts in; for any other host the HTTP fallback is anonymous.
Redirects are not followed and pagination links pointing to another origin
are ignored, so credentials are never forwarded to a different host.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Mapping
from urllib.parse import quote, urlencode, urljoin, urlsplit

try:  # httpx is present in the full image (dev requirements / huggingface_hub)
    import httpx
except ImportError:  # pragma: no cover - keeps app startup working without it
    httpx = None  # type: ignore[assignment]

from app.config import settings

logger = logging.getLogger(__name__)

DOCKER_HUB_ALIASES = {"docker.io", "index.docker.io", "registry-1.docker.io"}
DOCKER_HUB_PROBE_HOST = "registry-1.docker.io"

# OCI repository name grammar (lowercase path components separated by '/')
_REPO_PATH_RE = re.compile(
    r"^[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*"
    r"(?:/[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*)*$"
)
# OCI tag grammar
_TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$")

_LOCAL_HOST_SUFFIXES = (
    ".local",
    ".localhost",
    ".internal",
    ".lan",
    ".home",
    ".home.arpa",
    ".localdomain",
    ".test",
)

_MAX_ERROR_LEN = 300


@lru_cache(maxsize=16)
def _compile_exclusion_patterns(raw: str) -> tuple[re.Pattern[str], ...]:
    patterns: list[re.Pattern[str]] = []
    for token in re.split(r"[,;\s]+", (raw or "").strip()):
        if not token:
            continue
        parts: list[str] = []
        for char in token:
            if char == "*":
                parts.append(".*")
            elif char == "?":
                parts.append(".")
            else:
                parts.append(re.escape(char))
        try:
            patterns.append(re.compile(r"(?i)^" + "".join(parts) + r"$"))
        except re.error:
            continue
    return tuple(patterns)


def is_excluded_repository(repository: str) -> bool:
    """Whether a repository name matches the configured exclusion globs.

    Mirrors Argus's Harbor default (``*/cache``): buildkit/build-cache
    repositories contain many sha256 tags that are not pullable versions.
    Matching is case-insensitive and ``*`` may cross ``/``.
    """
    name = (repository or "").strip()
    if not name:
        return False
    patterns = _compile_exclusion_patterns(settings.REGISTRY_CATALOG_EXCLUDE_REPOSITORIES or "")
    return any(pattern.match(name) for pattern in patterns)


class RegistryCatalogError(Exception):
    """A Registry v2 catalog/tags request failed.

    ``str(exc)`` is always safe to show to an operator: it never contains
    credentials, Basic/Bearer headers or token values.
    """


def _clip(text: str, limit: int = _MAX_ERROR_LEN) -> str:
    return text[:limit]


def _user_agent() -> str:
    version = str(getattr(settings, "APP_VERSION", "") or "").strip()
    return f"MirrorX/{version} (registry-catalog)" if version else "MirrorX (registry-catalog)"


# ── Host / auth helpers ────────────────────────────────────────


def normalize_registry_host(value: str) -> str:
    """Return the canonical registry host (lowercase, no scheme/path).

    ``index.docker.io`` / ``registry-1.docker.io`` are folded into
    ``docker.io`` so configured registries and task references line up.
    Raises RegistryCatalogError for values that cannot be a registry host.
    """
    text = (value or "").strip()
    if not text:
        raise RegistryCatalogError("Registry 地址为空")
    text = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", text).rstrip("/")
    text = text.split("/", 1)[0]
    if (
        not text
        or len(text) > 255
        or any(ch in text for ch in ('"', "'", "@", "?", "#", "\\", "\x00"))
        or any(ch.isspace() or ord(ch) < 32 for ch in text)
    ):
        raise RegistryCatalogError("Registry 地址无效")
    try:
        parsed = urlsplit(f"//{text}")
        hostname = parsed.hostname or ""
        _ = parsed.port  # validates the port number
    except ValueError as exc:
        raise RegistryCatalogError("Registry 地址无效") from exc
    if not hostname:
        raise RegistryCatalogError("Registry 地址无效")
    host = text.lower()
    if host in DOCKER_HUB_ALIASES or hostname.lower() in DOCKER_HUB_ALIASES:
        return "docker.io"
    return host


def _is_local_registry(registry: str) -> bool:
    """True when the host is clearly a loopback / private / local name."""
    try:
        parsed = urlsplit(f"//{registry}")
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost" or host == "host.docker.internal":
        return True
    if host.endswith(_LOCAL_HOST_SUFFIXES):
        return True
    if "." not in host:
        # Single-label names (docker-compose service names such as "registry")
        # are never public internet hosts.
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified)


def _normalize_auth_key(key: str) -> str:
    value = (key or "").strip().lower()
    value = re.sub(r"^https?://", "", value)
    value = value.split("/", 1)[0]
    if value in DOCKER_HUB_ALIASES:
        value = "docker.io"
    return value


def _read_credentials(registry: str) -> tuple[str, str] | None:
    """Read (username, password) for a registry from REGISTRY_AUTH_FILE.

    Matches docker-style ``auths`` keys such as ``host``, ``host:port``,
    ``https://host/v1/``, ``http://host/v2/`` (and Docker Hub's
    ``https://index.docker.io/v1/``).
    """
    authfile = str(getattr(settings, "REGISTRY_AUTH_FILE", "") or "").strip()
    if not authfile or not os.path.isfile(authfile):
        return None
    try:
        with open(authfile, encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        logger.warning("Registry catalog: REGISTRY_AUTH_FILE is unreadable or not valid JSON; continuing anonymously")
        return None
    auths = data.get("auths") if isinstance(data, dict) else None
    if not isinstance(auths, dict):
        return None
    target = _normalize_auth_key(registry)
    entry = None
    for key, value in auths.items():
        if isinstance(key, str) and _normalize_auth_key(key) == target and isinstance(value, dict):
            entry = value
            break
    if entry is None:
        return None
    username = entry.get("username")
    password = entry.get("password")
    if isinstance(username, str) and isinstance(password, str):
        return username, password
    encoded = entry.get("auth")
    if not isinstance(encoded, str) or not encoded.strip():
        return None
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except Exception:
        logger.warning("Registry catalog: malformed auth entry for %s; continuing anonymously", target)
        return None
    if ":" not in decoded:
        logger.warning("Registry catalog: malformed auth entry for %s; continuing anonymously", target)
        return None
    user, secret = decoded.split(":", 1)
    return user, secret


def _basic_header(credentials: tuple[str, str] | None) -> str | None:
    if not credentials:
        return None
    username, password = credentials
    encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {encoded}"


def _parse_bearer_challenge(header_value: str) -> dict[str, str]:
    """Parse the Bearer parameters out of a WWW-Authenticate header."""
    if not header_value:
        return {}
    match = re.search(r"bearer\s+", header_value, flags=re.IGNORECASE)
    if not match:
        return {}
    params: dict[str, str] = {}
    for item in re.finditer(r'([A-Za-z_][\w-]*)=(?:"([^"]*)"|([^,\s]+))', header_value[match.end() :]):
        params[item.group(1).lower()] = item.group(2) if item.group(2) is not None else item.group(3)
    return params


# ── Pagination helpers ─────────────────────────────────────────


def _next_link(link_header: str, current_url: str) -> str | None:
    """Return the absolute URL of the rel="next" Link entry, if any."""
    if not link_header:
        return None
    for part in link_header.split(","):
        match = re.search(r"<([^>]+)>\s*;(.*)$", part.strip())
        if not match:
            continue
        rel = re.search(r'rel\s*=\s*(?:"([^"]*)"|([^;,\s]+))', match.group(2), flags=re.IGNORECASE)
        if not rel:
            continue
        rels = (rel.group(1) if rel.group(1) is not None else (rel.group(2) or "")).lower().split()
        if "next" in rels:
            try:
                return urljoin(current_url, match.group(1).strip())
            except ValueError:
                return None
    return None


def _same_origin_path(url: str, base_url: str) -> str | None:
    """Return url as an origin-relative path when it shares base_url's origin."""
    try:
        target = urlsplit(url)
        base = urlsplit(base_url)
        if target.scheme.lower() != base.scheme.lower():
            return None
        target_host = (target.hostname or "").lower()
        base_host = (base.hostname or "").lower()
        if not target_host or target_host != base_host:
            return None
        target_port = target.port or (443 if target.scheme.lower() == "https" else 80)
        base_port = base.port or (443 if base.scheme.lower() == "https" else 80)
        if target_port != base_port:
            return None
        if target.username is not None or target.password is not None:
            return None
    except ValueError:
        return None
    path = target.path or "/"
    if not path.startswith("/"):
        path = "/" + path
    if target.query:
        path = f"{path}?{target.query}"
    return path


def _describe_status(context: str, status: int) -> str:
    if status == 401:
        reason = "HTTP 401：需要认证、凭据无效，或该 Registry 未开放此接口"
    elif status == 403:
        reason = "HTTP 403：无权限访问"
    elif status == 404:
        reason = "HTTP 404：接口或仓库不存在"
    elif status == 405:
        reason = "HTTP 405：接口不被支持"
    elif status == 429:
        reason = "HTTP 429：被限流，请稍后重试"
    elif status == 501:
        reason = "HTTP 501：Registry 未实现此接口"
    elif status >= 500:
        reason = f"HTTP {status}：Registry 服务异常"
    elif 300 <= status < 400:
        reason = f"HTTP {status}：Registry 返回重定向，已停止跟随"
    else:
        reason = f"HTTP {status}"
    return f"{context}（{reason}）"


def _json_object(response: httpx.Response, what: str) -> dict[str, Any]:
    try:
        data = response.json()
    except (ValueError, UnicodeDecodeError):
        raise RegistryCatalogError(f"{what}不是有效 JSON") from None
    if not isinstance(data, dict):
        raise RegistryCatalogError(f"{what}格式异常（应为 JSON 对象）")
    return data


def _json_list(response: httpx.Response, what: str) -> list[Any]:
    try:
        data = response.json()
    except (ValueError, UnicodeDecodeError):
        raise RegistryCatalogError(f"{what}不是有效 JSON") from None
    if not isinstance(data, list):
        raise RegistryCatalogError(f"{what}格式异常（应为 JSON 数组）")
    return data


# ── Discovery result ───────────────────────────────────────────


@dataclass
class CatalogDiscovery:
    """Outcome of enumerating one registry via /v2/_catalog + tags/list."""

    registry: str
    repositories: list[str] = field(default_factory=list)
    tags: dict[str, list[str]] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)
    base_url: str = ""
    scheme: str = ""
    excluded_repositories: int = 0
    tag_scanned_repositories: int = 0
    tag_skipped_repositories: int = 0
    # Optional per-tag metadata captured from Harbor artifacts (digest, size,
    # platforms). Registry v2 tags/list has no such metadata.
    tag_details: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)


# ── Client ─────────────────────────────────────────────────────


class RegistryCatalogClient:
    """Bounded, read-only Registry HTTP API v2 client for one registry."""

    def __init__(
        self,
        registry: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        tls_verify: bool | None = None,
        allow_http: bool | None = None,
        connect_timeout: float | None = None,
        read_timeout: float | None = None,
        max_repositories: int | None = None,
        max_tags: int | None = None,
        catalog_page_size: int | None = None,
        tags_page_size: int | None = None,
    ):
        if httpx is None:  # pragma: no cover - defensive for slim installs
            raise RegistryCatalogError("Registry 目录发现需要 httpx，但当前环境未安装该库")
        self.registry = normalize_registry_host(registry)
        self.probe_host = DOCKER_HUB_PROBE_HOST if self.registry == "docker.io" else self.registry
        self.transport = transport
        self.tls_verify = bool(settings.REGISTRY_CATALOG_TLS_VERIFY) if tls_verify is None else bool(tls_verify)
        # HTTP fallback is attempted after a transport-level HTTPS failure for
        # every registry; credentials over plain HTTP are gated separately.
        self.allow_http = True if allow_http is None else bool(allow_http)
        self.allow_http_credentials = _is_local_registry(self.registry) or bool(settings.REGISTRY_CATALOG_INSECURE)
        self.connect_timeout = max(0.05, float(settings.REGISTRY_CATALOG_CONNECT_TIMEOUT if connect_timeout is None else connect_timeout))
        self.read_timeout = max(0.05, float(settings.REGISTRY_CATALOG_TIMEOUT if read_timeout is None else read_timeout))
        self.max_repositories = max(1, int(settings.REGISTRY_CATALOG_MAX_REPOSITORIES if max_repositories is None else max_repositories))
        self.max_tags = max(1, int(settings.REGISTRY_CATALOG_MAX_TAGS if max_tags is None else max_tags))
        self.catalog_page_size = max(
            1, int(settings.REGISTRY_CATALOG_REPO_PAGE_SIZE if catalog_page_size is None else catalog_page_size)
        )
        self.tags_page_size = max(
            1, int(settings.REGISTRY_CATALOG_TAG_PAGE_SIZE if tags_page_size is None else tags_page_size)
        )
        self._basic = _basic_header(_read_credentials(self.registry))
        # Token cache keyed by (base origin, default scope). Tokens are scoped
        # to the resolved origin so an https->http fallback never reuses them.
        self._tokens: dict[tuple[str, str], str] = {}
        self._client: httpx.AsyncClient | None = None
        self._base_url = ""
        self._scheme = ""
        self._repos_cache: list[str] | None = None

    # -- lifecycle -------------------------------------------------

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def scheme(self) -> str:
        return self._scheme

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - closing must never mask a result
                pass

    async def __aenter__(self) -> "RegistryCatalogClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    def _new_client(self) -> httpx.AsyncClient:
        timeout = httpx.Timeout(self.read_timeout, connect=self.connect_timeout)
        # Loopback/private registries should never be sent through an
        # inherited HTTP(S)_PROXY; public registries keep httpx's env handling.
        trust_env = not _is_local_registry(self.registry)
        if self.transport is not None:
            return httpx.AsyncClient(transport=self.transport, timeout=timeout, follow_redirects=False)
        # ``verify`` is only used for the real network transport (https).
        return httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            verify=self.tls_verify,
            trust_env=trust_env,
        )

    # -- auth / transport -----------------------------------------

    async def _fetch_token(
        self,
        client: httpx.AsyncClient,
        cache_key: tuple[str, str],
        realm: str,
        service: str,
        scope: str,
    ) -> str:
        try:
            parsed = urlsplit(realm)
            realm_ok = parsed.scheme in ("http", "https") and bool(parsed.netloc) and parsed.username is None and parsed.password is None
        except ValueError:
            realm_ok = False
        if not realm_ok:
            raise RegistryCatalogError("Registry Bearer 认证失败：realm 地址无效")
        params: dict[str, str] = {}
        if service:
            params["service"] = service
        if scope:
            params["scope"] = scope
        headers = {"Accept": "application/json", "User-Agent": _user_agent()}
        # Only hand the registry's Basic credentials to an HTTPS token
        # endpoint (or a local/private one), never over plain HTTP to the
        # public internet.
        if self._basic and (parsed.scheme == "https" or _is_local_registry(parsed.netloc)):
            headers["Authorization"] = self._basic
        try:
            response = await client.get(realm, params=params or None, headers=headers, follow_redirects=False)
        except httpx.TimeoutException:
            raise RegistryCatalogError("获取 Registry token 超时") from None
        except httpx.HTTPError as exc:
            raise RegistryCatalogError(f"获取 Registry token 失败（网络错误：{type(exc).__name__}）") from None
        if response.status_code != 200:
            raise RegistryCatalogError(f"获取 Registry token 失败（{_describe_status('token 接口', response.status_code)}）")
        data = _json_object(response, "Registry token 响应")
        token = data.get("token") or data.get("access_token")
        if not isinstance(token, str) or not token:
            raise RegistryCatalogError("Registry token 响应缺少 token 字段")
        self._tokens[cache_key] = token
        return token

    async def _authed_get(
        self,
        client: httpx.AsyncClient,
        base: str,
        url: str,
        *,
        params: Mapping[str, str] | None,
        scope: str,
    ) -> httpx.Response:
        headers = {"Accept": "application/json", "User-Agent": _user_agent()}
        cache_key = (base, scope)
        # Never hand credentials (Basic, cached Bearer, or a freshly fetched
        # token) to a non-local host over unencrypted HTTP unless the operator
        # explicitly set REGISTRY_CATALOG_INSECURE=true.
        anonymous_http = base.lower().startswith("http://") and not self.allow_http_credentials
        token = self._tokens.get(cache_key)
        if token and not anonymous_http:
            headers["Authorization"] = f"Bearer {token}"
        elif self._basic and not anonymous_http:
            headers["Authorization"] = self._basic
        response = await client.get(url, params=dict(params) if params else None, headers=headers)
        if response.status_code != 401:
            return response
        if anonymous_http:
            # Plain-HTTP registry requiring auth: report the 401, never fall
            # back to sending credentials or negotiating a token.
            return response
        challenge = _parse_bearer_challenge(response.headers.get("www-authenticate", ""))
        realm = (challenge.get("realm") or "").strip()
        if not realm:
            # Basic-only challenge (already answered with Basic when we have
            # credentials) or no usable challenge at all. One request only.
            return response
        effective_scope = (challenge.get("scope") or scope).strip()
        token = await self._fetch_token(client, cache_key, realm, (challenge.get("service") or "").strip(), effective_scope)
        retry_headers = {"Accept": "application/json", "User-Agent": _user_agent(), "Authorization": f"Bearer {token}"}
        # Exactly one retry with the fresh token. A second 401 is reported to
        # the caller as an error - never retried in a loop.
        return await client.get(url, params=dict(params) if params else None, headers=retry_headers)

    async def _get_page(self, path: str, *, params: Mapping[str, str] | None, scope: str) -> httpx.Response:
        """GET an origin-relative Registry API path, resolving https/http lazily."""
        if not path.startswith("/"):
            raise RegistryCatalogError("Registry 请求路径无效")
        if self._client is not None:
            try:
                return await self._authed_get(self._client, self._base_url, self._base_url + path, params=params, scope=scope)
            except httpx.TimeoutException as exc:
                raise RegistryCatalogError(f"请求 Registry HTTP API 超时（{type(exc).__name__}）") from None
            except httpx.HTTPError as exc:
                raise RegistryCatalogError(f"请求 Registry HTTP API 失败（网络错误：{type(exc).__name__}）") from None
        candidates = [("https", f"https://{self.probe_host}")]
        if self.allow_http:
            candidates.append(("http", f"http://{self.probe_host}"))
        failures: list[str] = []
        for scheme, base in candidates:
            client = self._new_client()
            try:
                response = await self._authed_get(client, base, base + path, params=params, scope=scope)
            except RegistryCatalogError:
                await client.aclose()
                raise
            except httpx.HTTPError as exc:
                # SSL handshake errors, connection refused/timeout, protocol
                # errors against a plain-HTTP port: try the next candidate.
                failures.append(f"{scheme} 失败（{type(exc).__name__}）")
                await client.aclose()
                continue
            self._client, self._base_url, self._scheme = client, base, scheme
            return response
        raise RegistryCatalogError("无法连接 Registry：" + "；".join(failures))

    # -- pagination ------------------------------------------------

    def _next_page(
        self,
        link_header: str,
        current_path: str,
        raw_items: list[Any],
        *,
        page_size: int,
        base_params: Mapping[str, str],
    ) -> tuple[str, dict[str, str] | None] | None:
        """Decide how to fetch the next page, or return None when done.

        Preference order: ``Link: <...>; rel="next"`` (same-origin only), then
        the Registry v2 ``last`` query parameter when a full page came back
        without a Link header.
        """
        current_url = self._base_url + current_path
        next_url = _next_link(link_header, current_url)
        if next_url is not None:
            next_path = _same_origin_path(next_url, self._base_url)
            # A Link header was present: either follow it (same origin) or
            # stop. Never fall back to `last` for a cross-origin Link.
            return (next_path, None) if next_path is not None else None
        if not raw_items or len(raw_items) < page_size:
            return None
        last = raw_items[-1]
        if not isinstance(last, str) or not last:
            return None
        params = dict(base_params)
        params["last"] = last
        return current_path, params

    async def list_repositories(self) -> list[str]:
        """Enumerate repositories via ``GET /v2/_catalog`` (bounded, paginated)."""
        if self._repos_cache is not None:
            return list(self._repos_cache)
        limit = self.max_repositories
        page_size = max(1, min(self.catalog_page_size, limit))
        base_params = {"n": str(page_size)}
        start = "/v2/_catalog"
        path = start
        params: dict[str, str] | None = dict(base_params)
        repositories: list[str] = []
        seen: set[str] = set()
        seen_pages: set[tuple[str, str]] = set()
        # Hard safety bound on pages: even a registry that returns one item
        # per page cannot keep us looping forever.
        max_pages = limit * 2 + 10
        for _ in range(max_pages):
            page_key = (path, urlencode(sorted((params or {}).items())))
            if page_key in seen_pages:
                break
            seen_pages.add(page_key)
            response = await self._get_page(path, params=params, scope="registry:catalog:*")
            if response.status_code != 200:
                raise RegistryCatalogError(_describe_status("读取仓库目录 /v2/_catalog 失败", response.status_code))
            data = _json_object(response, "Registry /_catalog 响应")
            raw_repos = data.get("repositories")
            if raw_repos is None:
                raw_repos = []
            if not isinstance(raw_repos, list):
                raise RegistryCatalogError("Registry /_catalog 响应格式异常：repositories 不是数组")
            added = 0
            for name in raw_repos:
                if not isinstance(name, str) or not _REPO_PATH_RE.fullmatch(name):
                    continue
                if name in seen:
                    continue
                if len(repositories) >= limit:
                    break
                seen.add(name)
                repositories.append(name)
                added += 1
            if len(repositories) >= limit or added == 0:
                break
            nxt = self._next_page(response.headers.get("link", ""), path, raw_repos, page_size=page_size, base_params=base_params)
            if nxt is None:
                break
            path, params = nxt
            if path == start:
                continue
        self._repos_cache = list(repositories)
        return repositories

    async def list_tags(self, repository: str) -> list[str]:
        """Enumerate tags for one repository via ``GET /v2/<repo>/tags/list``."""
        if not isinstance(repository, str) or not _REPO_PATH_RE.fullmatch(repository):
            raise RegistryCatalogError("仓库名称无效")
        limit = self.max_tags
        page_size = max(1, min(self.tags_page_size, limit))
        base_params = {"n": str(page_size)}
        encoded_repo = quote(repository, safe="/")
        path = f"/v2/{encoded_repo}/tags/list"
        params: dict[str, str] | None = dict(base_params)
        tags: list[str] = []
        seen: set[str] = set()
        seen_pages: set[tuple[str, str]] = set()
        max_pages = limit * 2 + 10
        for _ in range(max_pages):
            page_key = (path, urlencode(sorted((params or {}).items())))
            if page_key in seen_pages:
                break
            seen_pages.add(page_key)
            response = await self._get_page(path, params=params, scope=f"repository:{repository}:pull")
            if response.status_code != 200:
                raise RegistryCatalogError(_describe_status(f"读取仓库 {repository} 的标签失败", response.status_code))
            data = _json_object(response, f"仓库 {repository} 的 tags/list 响应")
            raw_tags = data.get("tags")
            if raw_tags is None:
                raw_tags = []
            if not isinstance(raw_tags, list):
                raise RegistryCatalogError(f"仓库 {repository} 的 tags/list 响应格式异常：tags 不是数组")
            added = 0
            for tag in raw_tags:
                if not isinstance(tag, str) or not _TAG_RE.fullmatch(tag):
                    continue
                if tag in seen:
                    continue
                if len(tags) >= limit:
                    break
                seen.add(tag)
                tags.append(tag)
                added += 1
            if len(tags) >= limit or added == 0:
                break
            nxt = self._next_page(response.headers.get("link", ""), path, raw_tags, page_size=page_size, base_params=base_params)
            if nxt is None:
                break
            path, params = nxt
        return tags


async def _is_harbor(client: RegistryCatalogClient) -> bool:
    """Probe Harbor's public systeminfo endpoint without failing discovery.

    This is a single lightweight request on the already-established origin.
    It deliberately does not run the Registry Bearer token challenge flow so
    a non-Harbor 401 from /v2/_catalog is never retried or amplified.
    """
    if client._client is None or not client._base_url:
        return False
    headers = {"Accept": "application/json", "User-Agent": _user_agent()}
    if client._basic and not (client._base_url.startswith("http://") and not client.allow_http_credentials):
        headers["Authorization"] = client._basic
    try:
        response = await client._client.get(client._base_url + "/api/v2.0/systeminfo", headers=headers)
    except Exception:
        return False
    if response.status_code != 200:
        return False
    try:
        data = response.json()
    except (ValueError, UnicodeDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    return any(
        key in data
        for key in ("harbor_version", "registry_url", "auth_mode", "with_chartmuseum", "project_creation_restriction")
    )


async def _harbor_list(
    client: RegistryCatalogClient,
    path: str,
    params: dict[str, str],
    what: str,
) -> list[Any]:
    response = await client._get_page(path, params=params, scope="")
    if response.status_code != 200:
        raise RegistryCatalogError(_describe_status(what, response.status_code))
    return _json_list(response, what)


def _select_tag_repositories(
    registry: str, repositories: list[str]
) -> tuple[list[str], list[str], int]:
    """Return ordered repositories, tag-scanned repositories and skipped count.

    ``REGISTRY_CATALOG_MAX_TAG_REPOSITORIES <= 0`` means no extra cap beyond
    ``REGISTRY_CATALOG_MAX_REPOSITORIES``. A positive value is an explicit
    safety cap; sorting makes truncation deterministic and skipped repositories
    are reported in the refresh response.
    """
    ordered = list(dict.fromkeys(repositories))
    raw = getattr(settings, "REGISTRY_CATALOG_MAX_TAG_REPOSITORIES", 0)
    try:
        limit = int(raw)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return ordered, ordered, 0
    ordered = sorted(ordered)
    selected = ordered[: max(1, limit)]
    skipped = len(ordered) - len(selected)
    if skipped > 0:
        logger.warning(
            "Registry %s tag scan truncated: scanned %d/%d repositories, skipped %d "
            "(REGISTRY_CATALOG_MAX_TAG_REPOSITORIES=%s; set 0 for no extra cap)",
            registry,
            len(selected),
            len(ordered),
            skipped,
            raw,
        )
    return ordered, selected, skipped


async def _discover_harbor(client: RegistryCatalogClient, result: CatalogDiscovery) -> CatalogDiscovery:
    """Enumerate Harbor projects -> repositories -> artifact tags (bounded)."""
    result.base_url = client.base_url
    result.scheme = client.scheme
    max_repositories = max(1, int(client.max_repositories))
    max_tags = max(1, int(client.max_tags))
    page_size = max(1, min(100, max_repositories))

    project_names: list[str] = []
    page = 1
    while len(project_names) < max_repositories and page <= max_repositories + 10:
        try:
            items = await _harbor_list(
                client,
                "/api/v2.0/projects",
                {"page": str(page), "page_size": str(page_size)},
                "读取 Harbor 项目列表失败",
            )
        except RegistryCatalogError as exc:
            result.errors.append({"registry": client.registry, "error": _clip(str(exc))})
            return result
        except Exception as exc:
            result.errors.append({"registry": client.registry, "error": _clip(f"{type(exc).__name__}: {exc}")})
            return result
        if not items:
            break
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if (
                isinstance(name, str)
                and name
                and "/" not in name
                and _REPO_PATH_RE.fullmatch(name)
                and name not in project_names
            ):
                project_names.append(name)
        if len(items) < page_size:
            break
        page += 1

    repositories: list[str] = []
    excluded_seen: set[str] = set()
    for project in project_names:
        if len(repositories) >= max_repositories:
            break
        remaining = max_repositories - len(repositories)
        repo_page_size = max(1, min(100, remaining))
        page = 1
        while len(repositories) < max_repositories and page <= max_repositories + 10:
            try:
                items = await _harbor_list(
                    client,
                    f"/api/v2.0/projects/{quote(project, safe='')}/repositories",
                    {"page": str(page), "page_size": str(repo_page_size)},
                    f"读取 Harbor 项目 {project} 的仓库列表失败",
                )
            except RegistryCatalogError as exc:
                result.errors.append({"registry": client.registry, "error": _clip(str(exc))})
                break
            except Exception as exc:
                result.errors.append({"registry": client.registry, "error": _clip(f"{type(exc).__name__}: {exc}")})
                break
            if not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                if not isinstance(name, str) or not name:
                    continue
                full = name if name.startswith(project + "/") else f"{project}/{name}"
                if not _REPO_PATH_RE.fullmatch(full):
                    continue
                if is_excluded_repository(full):
                    if full not in excluded_seen:
                        excluded_seen.add(full)
                        result.excluded_repositories += 1
                    continue
                if full in repositories:
                    continue
                if len(repositories) >= max_repositories:
                    break
                repositories.append(full)
            if len(items) < repo_page_size or len(repositories) >= max_repositories:
                break
            page += 1

    repositories, tag_repositories, tag_skipped = _select_tag_repositories(client.registry, repositories)
    result.repositories = list(repositories)
    result.tag_scanned_repositories = len(tag_repositories)
    result.tag_skipped_repositories = tag_skipped
    artifact_page_size = max(1, min(100, max_tags))
    for full in tag_repositories:
        if "/" not in full:
            continue
        project, repo_name = full.split("/", 1)
        encoded_repo = quote(quote(repo_name, safe=""), safe="")
        tags: list[str] = []
        seen: set[str] = set()
        page = 1
        while len(tags) < max_tags and page <= max_tags + 10:
            try:
                artifacts = await _harbor_list(
                    client,
                    f"/api/v2.0/projects/{quote(project, safe='')}/repositories/{encoded_repo}/artifacts",
                    {"page": str(page), "page_size": str(artifact_page_size), "with_tag": "true"},
                    f"读取 Harbor 仓库 {full} 的 Artifacts 失败",
                )
            except RegistryCatalogError as exc:
                result.errors.append(
                    {"registry": client.registry, "repository": f"{client.registry}/{full}", "error": _clip(str(exc))}
                )
                break
            except Exception as exc:
                result.errors.append(
                    {
                        "registry": client.registry,
                        "repository": f"{client.registry}/{full}",
                        "error": _clip(f"{type(exc).__name__}: {exc}"),
                    }
                )
                break
            if not artifacts:
                break
            for artifact in artifacts:
                if not isinstance(artifact, dict):
                    continue
                raw_tags = artifact.get("tags") or []
                if not isinstance(raw_tags, list):
                    continue
                raw_digest = artifact.get("digest")
                digest = raw_digest.strip() if isinstance(raw_digest, str) else ""
                raw_size = artifact.get("size")
                size_bytes = int(raw_size) if isinstance(raw_size, (int, float)) and raw_size > 0 else 0
                extra = artifact.get("extra_attrs") if isinstance(artifact.get("extra_attrs"), dict) else {}
                platform_obj = artifact.get("platform") if isinstance(artifact.get("platform"), dict) else {}
                os_name = extra.get("os") or platform_obj.get("os") or ""
                arch = extra.get("architecture") or platform_obj.get("architecture") or ""
                platforms = [f"{os_name}/{arch}"] if isinstance(os_name, str) and isinstance(arch, str) and os_name and arch else []
                for raw_tag in raw_tags:
                    tag = raw_tag.get("name") if isinstance(raw_tag, dict) else raw_tag if isinstance(raw_tag, str) else None
                    if not isinstance(tag, str) or not _TAG_RE.fullmatch(tag) or tag in seen:
                        continue
                    if len(tags) >= max_tags:
                        break
                    seen.add(tag)
                    tags.append(tag)
                    if digest or size_bytes or platforms:
                        result.tag_details.setdefault(full, {})[tag] = {
                            "digest": digest,
                            "size_bytes": size_bytes,
                            "platforms": platforms,
                        }
            if len(artifacts) < artifact_page_size or len(tags) >= max_tags:
                break
            page += 1
        result.tags[full] = tags
    return result


async def discover_registry(
    registry: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    **client_options: Any,
) -> CatalogDiscovery:
    """Best-effort live discovery for one registry.

    Never raises for registry/network errors: they are returned in
    ``CatalogDiscovery.errors`` (catalogue failure -> one registry-level
    error, tags/list failure -> one repository-level error, other repos keep
    going). Cancellation still propagates.
    """
    result = CatalogDiscovery(registry=str(registry or "").strip())
    try:
        client = RegistryCatalogClient(registry, transport=transport, **client_options)
    except RegistryCatalogError as exc:
        result.errors.append({"registry": result.registry, "error": _clip(str(exc))})
        return result
    result.registry = client.registry
    try:
        try:
            repositories = await client.list_repositories()
        except RegistryCatalogError as exc:
            # Harbor does not normally expose a usable /v2/_catalog; only
            # when the v2 catalog call fails do we spend one probe on Harbor's
            # REST API, keeping ordinary Registry v2 traffic unchanged.
            if await _is_harbor(client):
                return await _discover_harbor(client, result)
            result.base_url = client.base_url
            result.scheme = client.scheme
            result.errors.append({"registry": client.registry, "error": _clip(str(exc))})
            return result
        except Exception as exc:  # defensive: discovery must not break known-ref refresh
            result.base_url = client.base_url
            result.scheme = client.scheme
            result.errors.append({"registry": client.registry, "error": _clip(f"{type(exc).__name__}: {exc}")})
            return result
        if not repositories and await _is_harbor(client):
            # Some Harbor deployments answer /v2/_catalog with an empty list
            # instead of an error; use the project/repository API in that case.
            return await _discover_harbor(client, result)
        kept_repositories: list[str] = []
        for repository in repositories:
            if is_excluded_repository(repository):
                result.excluded_repositories += 1
            else:
                kept_repositories.append(repository)
        repositories, tag_repositories, tag_skipped = _select_tag_repositories(client.registry, kept_repositories)
        result.repositories = list(repositories)
        result.tag_scanned_repositories = len(tag_repositories)
        result.tag_skipped_repositories = tag_skipped
        result.base_url = client.base_url
        result.scheme = client.scheme
        for repository in tag_repositories:
            try:
                tags = await client.list_tags(repository)
            except RegistryCatalogError as exc:
                result.errors.append(
                    {
                        "registry": client.registry,
                        "repository": f"{client.registry}/{repository}",
                        "error": _clip(str(exc)),
                    }
                )
                continue
            except Exception as exc:  # defensive: one bad repo must not stop the rest
                result.errors.append(
                    {
                        "registry": client.registry,
                        "repository": f"{client.registry}/{repository}",
                        "error": _clip(f"{type(exc).__name__}: {exc}"),
                    }
                )
                continue
            result.tags[repository] = tags
        return result
    finally:
        await client.aclose()
