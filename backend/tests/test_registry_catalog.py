"""Tests for live Registry v2 catalog discovery and the Registry browser merge."""
from __future__ import annotations

import asyncio
import base64
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

import httpx
import pytest

from app.config import settings
from app.features.images import bundle_service, registry_catalog
from app.features.images.registry_catalog import CatalogDiscovery
from app.features.models.orm import ImageBundle, RegistryImage
from app.features.sync.discovery import DiscoveryError
from app.features.tasks.models import SyncTask


# ── Helpers ────────────────────────────────────────────────────


def _task(db, source="quay.io/org/demo:v1", target="harbor.local/demo:v1", kind="image_sync"):
    t = SyncTask(
        source_image=source,
        target_image=target,
        schedule="",
        task_type="once",
        status="active",
        last_status="success",
        kind=kind,
    )
    db.add(t)
    db.commit()
    return t


def _bundle(db, source_ref, name="bundle-1"):
    row = ImageBundle(bundle_name=name, source_ref=source_ref, state="exported")
    db.add(row)
    db.commit()
    return row


def _fake_skopeo(monkeypatch, tags_by_repo):
    calls: list[str] = []

    async def fake_list_tags(repo_ref: str):
        calls.append(repo_ref)
        value = tags_by_repo.get(repo_ref)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise DiscoveryError(f"unexpected list_tags call: {repo_ref}")
        return list(value)

    monkeypatch.setattr(bundle_service, "list_tags", fake_list_tags)
    return calls


def _fake_discovery(monkeypatch, by_registry):
    calls: list[str] = []

    async def fake_discover(registry: str):
        calls.append(registry)
        value = by_registry.get(registry)
        if isinstance(value, Exception):
            raise value
        if value is None:
            return CatalogDiscovery(
                registry=registry,
                errors=[{"registry": registry, "error": "unexpected registry in test"}],
            )
        return value

    monkeypatch.setattr(bundle_service, "discover_registry", fake_discover)
    return calls


def _discovery_via_transport(monkeypatch, transport, **options):
    async def fake_discover(registry: str):
        return await registry_catalog.discover_registry(registry, transport=transport, **options)

    monkeypatch.setattr(bundle_service, "discover_registry", fake_discover)


def _auth_file(tmp_path, monkeypatch, data):
    path = tmp_path / "auth.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(settings, "REGISTRY_AUTH_FILE", str(path))
    return path


def _b64(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def _base_settings(monkeypatch, tmp_path, managed=""):
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", managed)
    monkeypatch.setattr(settings, "REGISTRY_AUTH_FILE", str(tmp_path / "missing-auth.json"))
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_INSECURE", False)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_TLS_VERIFY", True)


# ── Client-level discovery tests (httpx.MockTransport) ─────────


def test_discover_paginates_catalog_and_tags_with_link_and_last(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    catalog_pages = {
        None: (["team/app", "team/other"], '<https://registry.example.com/v2/_catalog?last=team%2Fother&n=2>; rel="next"'),
        "team/other": (["team/third", "team/fourth"], '</v2/_catalog?last=team%2Ffourth&n=2>; rel="next"'),
        "team/fourth": (["team/fifth"], None),
    }
    requests_seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(request)
        params = request.url.params
        if request.url.path == "/v2/_catalog":
            last = params.get("last")
            assert last in catalog_pages, f"unexpected catalog last={last!r}"
            repos, link = catalog_pages[last]
            headers = {"Link": link} if link else {}
            return httpx.Response(200, json={"repositories": repos}, headers=headers)
        repo = request.url.path[len("/v2/") : -len("/tags/list")] if request.url.path.endswith("/tags/list") else None
        if repo == "team/app":
            last = params.get("last")
            if last is None:
                return httpx.Response(
                    200,
                    json={"name": "team/app", "tags": ["v1", "v2"]},
                    headers={"Link": '</v2/team/app/tags/list?last=v2&n=2>; rel="next"'},
                )
            assert last == "v2"
            return httpx.Response(200, json={"name": "team/app", "tags": ["v3", "v3", "bad tag!", 42]})
        if repo == "team/other":
            last = params.get("last")
            if last is None:
                # No Link header, full page -> the client must use ?last=
                return httpx.Response(200, json={"name": "team/other", "tags": ["latest", "1.0"]})
            assert last == "1.0", last
            return httpx.Response(200, json={"name": "team/other", "tags": ["2.0"]})
        if repo == "team/third":
            return httpx.Response(200, json={"name": "team/third", "tags": None})
        if repo == "team/fourth":
            return httpx.Response(200, json={"name": "team/fourth", "tags": []})
        if repo == "team/fifth":
            return httpx.Response(200, json={"name": "team/fifth", "tags": ["v1"]})
        return httpx.Response(404, json={"errors": [{"code": "NAME_UNKNOWN"}]})

    result = asyncio.run(
        registry_catalog.discover_registry(
            host,
            transport=httpx.MockTransport(handler),
            catalog_page_size=2,
            tags_page_size=2,
            max_repositories=50,
            max_tags=50,
        )
    )
    assert result.errors == []
    assert result.repositories == ["team/app", "team/other", "team/third", "team/fourth", "team/fifth"]
    assert result.tags == {
        "team/app": ["v1", "v2", "v3"],
        "team/other": ["latest", "1.0", "2.0"],
        "team/third": [],
        "team/fourth": [],
        "team/fifth": ["v1"],
    }
    assert result.base_url == f"https://{host}" and result.scheme == "https"
    # No auth file -> no credential headers ever leave the process.
    assert all("authorization" not in request.headers for request in requests_seen)
    assert all(request.headers["user-agent"].startswith("MirrorX/") for request in requests_seen)
    # `n` was sent on the first page of each endpoint.
    first_catalog = next(r for r in requests_seen if r.url.path == "/v2/_catalog")
    assert first_catalog.url.params["n"] == "2"
    # The Link header's relative next URL was resolved and its query preserved.
    app_requests = [r for r in requests_seen if r.url.path == "/v2/team/app/tags/list"]
    assert [r.url.params.get("last") for r in app_requests] == [None, "v2"]
    assert [r.url.params.get("n") for r in app_requests] == ["2", "2"]


def test_discover_repository_cap_stops_pagination(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    catalog_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if request.url.path == "/v2/_catalog":
            catalog_requests.append(dict(params))
            start = int(params.get("last", "-1").rsplit("r", 1)[-1]) + 1 if params.get("last") else 0
            page = [f"team/r{start}", f"team/r{start + 1}"]
            return httpx.Response(
                200,
                json={"repositories": page},
                headers={"Link": f'</v2/_catalog?last={quote(page[-1], safe="")}&n=2>; rel="next"'},
            )
        repo = request.url.path[len("/v2/") : -len("/tags/list")]
        return httpx.Response(200, json={"name": repo, "tags": ["latest"]})

    result = asyncio.run(
        registry_catalog.discover_registry(
            host,
            transport=httpx.MockTransport(handler),
            catalog_page_size=2,
            tags_page_size=10,
            max_repositories=5,
            max_tags=10,
        )
    )
    assert result.errors == []
    assert result.repositories == ["team/r0", "team/r1", "team/r2", "team/r3", "team/r4"]
    assert len(catalog_requests) == 3  # 2 + 2 + 1(stopped at cap); no 4th page fetched
    assert [repo.get("last") for repo in catalog_requests] == [None, "team/r1", "team/r3"]
    assert list(result.tags) == result.repositories


def test_discover_tags_cap_stops_pagination(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    tag_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": ["team/big"]})
        assert request.url.path == "/v2/team/big/tags/list"
        params = request.url.params
        tag_requests.append(dict(params))
        start = int(params.get("last", "-1").rsplit("t", 1)[-1]) + 1 if params.get("last") else 0
        page = [f"t{start}", f"t{start + 1}"]
        return httpx.Response(
            200,
            json={"name": "team/big", "tags": page},
            headers={"Link": f'</v2/team/big/tags/list?last={page[-1]}&n=2>; rel="next"'},
        )

    result = asyncio.run(
        registry_catalog.discover_registry(
            host,
            transport=httpx.MockTransport(handler),
            catalog_page_size=10,
            tags_page_size=2,
            max_repositories=10,
            max_tags=3,
        )
    )
    assert result.errors == []
    assert result.tags == {"team/big": ["t0", "t1", "t2"]}
    assert len(tag_requests) == 2
    assert [item.get("last") for item in tag_requests] == [None, "t1"]


def test_discover_skips_invalid_repository_and_tag_values(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/_catalog":
            return httpx.Response(
                200,
                json={
                    "repositories": [
                        "team/app",
                        "../evil",
                        "UPPER/repo",
                        "team/app",
                        123,
                        "team/space repo",
                        "team/a_b.c-d",
                        "team/app/",
                    ]
                },
            )
        fetched.append(request.url.path)
        return httpx.Response(200, json={"name": "x", "tags": ["v1", "", "bad tag", "v2", "v1", None]})

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler), tags_page_size=10)
    )
    assert result.errors == []
    assert result.repositories == ["team/app", "team/a_b.c-d"]
    assert fetched == ["/v2/team/app/tags/list", "/v2/team/a_b.c-d/tags/list"]
    assert result.tags["team/app"] == ["v1", "v2"]


def test_discover_ignores_cross_origin_link(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    seen_hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        if request.url.path == "/v2/_catalog":
            # Full page with a next link that points to another origin: the
            # client must stop pagination and never send credentials there.
            return httpx.Response(
                200,
                json={"repositories": ["team/a"]},
                headers={"Link": '<https://evil.example.net/v2/_catalog?last=team%2Fa&n=1>; rel="next"'},
            )
        return httpx.Response(200, json={"name": "team/a", "tags": ["v1"]})

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler), catalog_page_size=1)
    )
    assert result.errors == []
    assert result.repositories == ["team/a"]
    assert set(seen_hosts) == {host}
    assert result.tags == {"team/a": ["v1"]}


def test_discover_empty_catalog_and_empty_tags_are_not_errors(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": []})
        return httpx.Response(500, json={})

    result = asyncio.run(registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler)))
    assert result.repositories == [] and result.tags == {} and result.errors == []

    def handler2(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": ["team/empty"]})
        return httpx.Response(200, json={"name": "team/empty", "tags": None})

    result2 = asyncio.run(registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler2)))
    assert result2.repositories == ["team/empty"]
    assert result2.tags == {"team/empty": []}
    assert result2.errors == []


@pytest.mark.parametrize("status", [401, 403, 404, 500, 501])
def test_discover_catalog_http_error_is_registry_level_non_fatal(tmp_path, monkeypatch, status):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, json={"errors": [{"code": "X", "message": "denied"}]})

    result = asyncio.run(registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler)))
    assert result.repositories == [] and result.tags == {}
    assert len(calls) == 2  # catalog error + one Harbor probe; neither is retried
    assert len(result.errors) == 1
    error = result.errors[0]
    assert error["registry"] == host and "error" in error
    assert f"HTTP {status}" in error["error"]
    assert "denied" not in error["error"]  # response body is not echoed


def test_discover_network_error_recorded_without_raising(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    result = asyncio.run(
        registry_catalog.discover_registry("registry.example.com", transport=httpx.MockTransport(handler))
    )
    assert result.repositories == [] and result.tags == {}
    assert len(result.errors) == 1
    assert result.errors[0]["registry"] == "registry.example.com"
    assert "ConnectError" in result.errors[0]["error"]


def test_public_hostname_http_fallback_is_anonymous_without_insecure_opt_in(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    _auth_file(tmp_path, monkeypatch, {"auths": {host: {"auth": _b64("robot:public-secret")}}})
    token_calls = []
    http_auth = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.example.com":
            token_calls.append(request)
            return httpx.Response(200, json={"token": "should-not-be-fetched"})
        if request.url.scheme == "https":
            raise httpx.ConnectError("tls handshake failed", request=request)
        http_auth.append(request.headers.get("authorization", ""))
        if request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": ["team/app"]})
        return httpx.Response(200, json={"name": "team/app", "tags": ["v1"]})

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
    )
    assert result.errors == []
    assert result.scheme == "http" and result.base_url == f"http://{host}"
    assert result.repositories == ["team/app"] and result.tags == {"team/app": ["v1"]}
    # Anonymous fallback: the stored registry credentials are never sent over
    # plain HTTP to a non-local host unless REGISTRY_CATALOG_INSECURE=true.
    assert http_auth == ["", ""]
    assert token_calls == []


def test_insecure_opt_in_sends_credentials_on_http_fallback(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_INSECURE", True)
    host = "registry.example.com"
    password = "insecure-opt-in-secret"
    _auth_file(tmp_path, monkeypatch, {"auths": {host: {"auth": _b64(f"robot:{password}")}}})
    expected = "Basic " + _b64(f"robot:{password}")
    http_auth = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.scheme == "https":
            raise httpx.ConnectError("tls handshake failed", request=request)
        http_auth.append(request.headers.get("authorization", ""))
        if request.headers.get("authorization") != expected:
            return httpx.Response(401, headers={"WWW-Authenticate": 'Basic realm="test"'}, json={})
        if request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": ["team/app"]})
        return httpx.Response(200, json={"name": "team/app", "tags": ["v1"]})

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
    )
    assert result.errors == [] and result.scheme == "http"
    assert result.repositories == ["team/app"] and result.tags == {"team/app": ["v1"]}
    assert http_auth == [expected, expected]
    assert password not in json.dumps(result, default=str)


def test_public_http_fallback_401_is_final_and_never_negotiates_credentials(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    secret = "should-not-leak-secret"
    _auth_file(tmp_path, monkeypatch, {"auths": {host: {"auth": _b64(f"robot:{secret}")}}})
    token_calls = []
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.example.com":
            token_calls.append(request)
            return httpx.Response(200, json={"token": "should-not-be-fetched"})
        calls.append(request)
        if request.url.scheme == "https":
            raise httpx.ConnectError("tls handshake failed", request=request)
        return httpx.Response(
            401,
            headers={"WWW-Authenticate": 'Bearer realm="https://auth.example.com/token",service="registry.example.com"'},
            json={},
        )

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
    )
    assert result.repositories == [] and result.scheme == "http"
    assert len(result.errors) == 1 and "HTTP 401" in result.errors[0]["error"]
    assert token_calls == []
    http_requests = [r for r in calls if r.url.scheme == "http"]
    assert len(http_requests) == 2  # catalog 401 + one anonymous Harbor probe; neither is retried
    assert "authorization" not in http_requests[0].headers
    assert secret not in json.dumps(result, default=str)


def test_local_host_auto_falls_back_to_http_on_transport_error(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    for host in ("localhost:5000", "127.0.0.1:5000", "registry:5000", "harbor.internal"):
        attempted = []

        def handler(request: httpx.Request) -> httpx.Response:
            attempted.append(request.url.scheme)
            if request.url.scheme == "https":
                raise httpx.RemoteProtocolError("server speaks plain http", request=request)
            if request.url.path == "/v2/_catalog":
                return httpx.Response(200, json={"repositories": ["team/app"]})
            if request.url.path == "/v2/team/app/tags/list":
                return httpx.Response(200, json={"name": "team/app", "tags": ["v1"]})
            return httpx.Response(404, json={})

        result = asyncio.run(
            registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
        )
        assert result.errors == [], host
        assert result.scheme == "http" and result.base_url == f"http://{host}"
        assert result.repositories == ["team/app"] and result.tags == {"team/app": ["v1"]}
        assert attempted[0] == "https" and set(attempted[1:]) == {"http"}


# ── Authentication tests ───────────────────────────────────────


@pytest.mark.parametrize(
    "auth_key",
    [
        "registry.example.com",
        "https://registry.example.com/v1/",
        "http://registry.example.com/v2/",
        "https://registry.example.com/",
    ],
)
def test_basic_auth_matches_auth_file_host_forms(tmp_path, monkeypatch, auth_key):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    username, password = "robot", "p@ss:w/rd-basic"
    _auth_file(tmp_path, monkeypatch, {"auths": {auth_key: {"auth": _b64(f"{username}:{password}")}}})
    expected = "Basic " + _b64(f"{username}:{password}")
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        if request.headers.get("authorization") != expected:
            return httpx.Response(401, headers={"WWW-Authenticate": 'Basic realm="test"'}, json={})
        if request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": ["team/app"]})
        if request.url.path == "/v2/team/app/tags/list":
            return httpx.Response(200, json={"name": "team/app", "tags": ["v1"]})
        return httpx.Response(404, json={})

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
    )
    assert result.errors == []
    assert result.repositories == ["team/app"] and result.tags == {"team/app": ["v1"]}
    assert seen_auth == [expected, expected]
    assert password not in json.dumps(result, default=str)


def test_bad_basic_credentials_report_401_without_leaking_secret(tmp_path, monkeypatch, caplog):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    secret = "wrong-secret-xyz-123"
    _auth_file(tmp_path, monkeypatch, {"auths": {host: {"auth": _b64(f"robot:{secret}")}}})
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(401, headers={"WWW-Authenticate": 'Basic realm="test"'}, json={})

    with caplog.at_level("DEBUG"):
        result = asyncio.run(
            registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
        )
    assert len(calls) == 2  # Basic 401 + one Harbor probe, no retry loop
    assert result.repositories == [] and len(result.errors) == 1
    assert "HTTP 401" in result.errors[0]["error"]
    assert secret not in json.dumps(result, default=str)
    assert secret not in caplog.text
    # The header was sent (to the registry itself) but never surfaces in errors.
    assert calls[0].headers["authorization"].startswith("Basic ")


@pytest.mark.parametrize("with_creds", [True, False])
def test_bearer_token_flow_scopes_and_caching(tmp_path, monkeypatch, with_creds):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    realm = "https://auth.example.com/token"
    password = "bearer-secret-pw-456"
    if with_creds:
        _auth_file(tmp_path, monkeypatch, {"auths": {host: {"auth": _b64(f"robot:{password}")}}})
    basic = "Basic " + _b64(f"robot:{password}")
    state = {"tokens": [], "registry": []}

    def token_for(scope: str) -> str:
        return "tok::" + scope

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.example.com" and request.url.path == "/token":
            state["tokens"].append(
                {
                    "authorization": request.headers.get("authorization", ""),
                    "service": request.url.params.get("service"),
                    "scope": request.url.params.get("scope"),
                }
            )
            return httpx.Response(200, json={"access_token": token_for(request.url.params.get("scope", ""))})
        state["registry"].append((request.url.path, request.headers.get("authorization", "")))
        if request.url.path == "/v2/_catalog":
            expected = "Bearer " + token_for("registry:catalog:*")
            if request.headers.get("authorization") != expected:
                return httpx.Response(
                    401,
                    headers={
                        "WWW-Authenticate": f'Bearer realm="{realm}",service="registry.example.com",scope="registry:catalog:*"'
                    },
                    json={},
                )
            if request.url.params.get("last") is None:
                return httpx.Response(
                    200,
                    json={"repositories": ["team/app"]},
                    headers={"Link": '</v2/_catalog?last=team/app&n=1>; rel="next"'},
                )
            if request.url.params["last"] == "team/app":
                return httpx.Response(200, json={"repositories": ["team/other"]})
            # Full page without a Link header: the client probes ?last= and
            # gets an empty page, which ends pagination.
            assert request.url.params["last"] == "team/other"
            return httpx.Response(200, json={"repositories": []})
        if request.url.path == "/v2/team/app/tags/list":
            # Challenge WITHOUT a scope: the client must ask for the
            # repository pull scope itself.
            expected = "Bearer " + token_for("repository:team/app:pull")
            if request.headers.get("authorization") != expected:
                return httpx.Response(
                    401,
                    headers={"WWW-Authenticate": f'Bearer realm="{realm}",service="registry.example.com"'},
                    json={},
                )
            return httpx.Response(200, json={"name": "team/app", "tags": ["v1"]})
        if request.url.path == "/v2/team/other/tags/list":
            expected = "Bearer " + token_for("repository:team/other:pull")
            if request.headers.get("authorization") != expected:
                return httpx.Response(
                    401,
                    headers={
                        "WWW-Authenticate": f'Bearer realm="{realm}",service="registry.example.com",scope="repository:team/other:pull"'
                    },
                    json={},
                )
            return httpx.Response(200, json={"name": "team/other", "tags": ["latest"]})
        return httpx.Response(404, json={})

    result = asyncio.run(
        registry_catalog.discover_registry(
            host,
            transport=httpx.MockTransport(handler),
            catalog_page_size=1,
            tags_page_size=10,
        )
    )
    assert result.errors == []
    assert result.repositories == ["team/app", "team/other"]
    assert result.tags == {"team/app": ["v1"], "team/other": ["latest"]}
    # One token per scope even though the catalog spans two pages.
    assert [item["scope"] for item in state["tokens"]] == [
        "registry:catalog:*",
        "repository:team/app:pull",
        "repository:team/other:pull",
    ]
    assert all(item["service"] == "registry.example.com" for item in state["tokens"])
    for item in state["tokens"]:
        if with_creds:
            assert item["authorization"] == basic
        else:
            assert item["authorization"] == ""
    # Catalog page 2 reused the cached Bearer token (no Basic, no second token).
    catalog_calls = [auth for path, auth in state["registry"] if path == "/v2/_catalog"]
    assert catalog_calls[2] == catalog_calls[3] == "Bearer " + token_for("registry:catalog:*")
    if with_creds:
        # The first (unauthenticated-by-token) call carries Basic, retries use Bearer.
        assert catalog_calls[0] == basic and catalog_calls[1].startswith("Bearer ")
    else:
        assert catalog_calls[0] == "" and catalog_calls[1].startswith("Bearer ")
    serialized = json.dumps(result, default=str) + repr(result)
    assert password not in serialized and "tok::" not in serialized


def test_bearer_token_failure_is_reported_once_and_not_retried(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    registry_calls = []
    token_calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.example.com":
            token_calls.append(request)
            return httpx.Response(401, json={"errors": [{"code": "UNAUTHORIZED"}]})
        registry_calls.append(request)
        return httpx.Response(
            401,
            headers={"WWW-Authenticate": 'Bearer realm="https://auth.example.com/token",service="registry.docker.io"'},
            json={},
        )

    # registry-1.docker.io is folded into docker.io and probed at the Docker Hub
    # endpoint; a 401 Bearer challenge must not turn into an endless retry.
    result = asyncio.run(
        registry_catalog.discover_registry("registry-1.docker.io", transport=httpx.MockTransport(handler))
    )
    assert result.registry == "docker.io"
    assert result.repositories == [] and result.tags == {}
    assert len(registry_calls) == 1  # token failure happens before any usable origin is cached
    assert len(token_calls) == 1
    # No plain-http downgrade for a public host.
    assert all(r.url.scheme == "https" for r in registry_calls + token_calls)
    assert len(result.errors) == 1
    error = result.errors[0]
    assert error["registry"] == "docker.io" and "token" in error["error"] and "401" in error["error"]


def test_registry_rejecting_fresh_bearer_token_stops_after_one_retry(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    token_secret = "token-value-secret-789"
    registry_calls = []
    token_calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.example.com":
            token_calls.append(request)
            return httpx.Response(200, json={"token": token_secret})
        registry_calls.append(request)
        return httpx.Response(
            401,
            headers={"WWW-Authenticate": 'Bearer realm="https://auth.example.com/token",service="registry.example.com"'},
            json={},
        )

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
    )
    assert len(registry_calls) == 3  # initial 401 + exactly one Bearer retry + one Harbor probe
    assert len(token_calls) == 1
    assert result.repositories == [] and len(result.errors) == 1
    assert "HTTP 401" in result.errors[0]["error"]
    assert token_secret not in json.dumps(result, default=str)
    assert token_secret not in repr(result)


def test_auth_file_malformed_entry_is_ignored(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "registry.example.com"
    _auth_file(tmp_path, monkeypatch, {"auths": {host: {"auth": "!!!not-base64!!!"}}})
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization", ""))
        if request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": []})
        return httpx.Response(500, json={})

    result = asyncio.run(
        registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler))
    )
    assert result.errors == []
    # Empty /v2/_catalog is followed by one anonymous Harbor systeminfo probe.
    assert seen == ["", ""]


# ── Refresh + merge flow (bundle_service) ──────────────────────


def test_refresh_discovers_configured_registry_with_real_http_registry_v2(db_session, monkeypatch, tmp_path):
    """A real local HTTP server (no auth, like `registry:2` on :5000) end to end.

    The registry is HTTP-only and has no task/bundle references at all. The
    client first tries https, the TLS handshake against a plain HTTP port
    fails, and it falls back to http for 127.0.0.1.
    """
    _base_settings(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_TIMEOUT", 0.6)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_CONNECT_TIMEOUT", 0.6)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_REPO_PAGE_SIZE", 2)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_TAG_PAGE_SIZE", 2)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_MAX_REPOSITORIES", 50)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_MAX_TAGS", 50)

    catalog = ["models/qwen", "models/llama", "tools/curl"]
    tags = {
        "models/qwen": ["latest", "v1", "v2"],
        "models/llama": ["latest"],
        "tools/curl": ["8.0", "8.1"],
    }
    requests_seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):  # noqa: A002 - silence test server
            pass

        def _send(self, status: int, payload: dict, headers: dict | None = None) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def do_GET(self):  # noqa: N802
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            requests_seen.append(
                {
                    "path": parsed.path,
                    "query": query,
                    "authorization": self.headers.get("Authorization"),
                    "user_agent": self.headers.get("User-Agent"),
                }
            )
            try:
                n = int((query.get("n") or ["100"])[0])
            except ValueError:
                n = 100
            last = (query.get("last") or [None])[0]
            if parsed.path == "/v2/_catalog":
                start = catalog.index(last) + 1 if last in catalog else 0
                page = catalog[start : start + n]
                self._send(200, {"repositories": page})
                return
            if parsed.path.startswith("/v2/") and parsed.path.endswith("/tags/list"):
                repo = parsed.path[len("/v2/") : -len("/tags/list")]
                all_tags = tags.get(repo)
                if all_tags is None:
                    self._send(404, {"errors": [{"code": "NAME_UNKNOWN"}]})
                    return
                start = all_tags.index(last) + 1 if last in all_tags else 0
                page = all_tags[start : start + n]
                headers = {}
                if start + n < len(all_tags):
                    nxt = all_tags[start + n - 1]
                    headers["Link"] = f'</v2/{repo}/tags/list?last={nxt}&n={n}>; rel="next"'
                self._send(200, {"name": repo, "tags": page}, headers)
                return
            self._send(404, {"errors": [{"code": "NAME_UNKNOWN"}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        registry = f"127.0.0.1:{port}"
        monkeypatch.setattr(settings, "MANAGED_REGISTRIES", registry)
        skopeo_calls = _fake_skopeo(monkeypatch, {})

        result = asyncio.run(bundle_service.refresh_registry_cache(db_session))
        assert result["errors"] == []
        assert result["refreshed"] == 6  # 3 + 1 + 2 tags
        assert result["repositories"] == 3
        assert result["registries_checked"] == 1
        assert result["discovered_repositories"] == 3
        assert skopeo_calls == []  # no known refs -> no skopeo needed for catalog discovery

        # The plain-HTTP server only ever saw unauthenticated requests.
        assert requests_seen, "the local HTTP server was never reached"
        assert all(item["authorization"] is None for item in requests_seen)
        assert all((item["user_agent"] or "").startswith("MirrorX/") for item in requests_seen)
        assert requests_seen[0]["path"] == "/v2/_catalog"
        # Pagination actually happened over the wire.
        assert any(item["path"] == "/v2/_catalog" and item["query"].get("last") == ["models/llama"] for item in requests_seen)
        assert any(item["path"] == "/v2/models/qwen/tags/list" and item["query"].get("last") == ["v1"] for item in requests_seen)

        registries = bundle_service.list_registries(db_session)
        assert registries["total"] == 1
        item = registries["items"][0]
        assert item["id"] == registry and item["configured"] is True
        assert item["count"] == 6 and item["source"] == "configured" and item["online"] is True

        listing = bundle_service.list_registry_images(db_session, registry=registry)
        assert listing["registry"] == registry and listing["total"] == 6
        ids = [entry["id"] for entry in listing["items"]]
        assert ids == [
            f"{registry}/models/llama:latest",
            f"{registry}/models/qwen:latest",
            f"{registry}/models/qwen:v1",
            f"{registry}/models/qwen:v2",
            f"{registry}/tools/curl:8.0",
            f"{registry}/tools/curl:8.1",
        ]
        for entry in listing["items"]:
            assert entry["source"] == "catalog"
            assert entry["last_seen_at"].endswith("+00:00")
            assert entry["updated_at"].endswith("+00:00")

        # q filtering, registry scoping, and the all-registries view
        assert [e["tag"] for e in bundle_service.list_registry_images(db_session, registry=registry, q="QWEN")["items"]] == ["latest", "v1", "v2"]
        assert bundle_service.list_registry_images(db_session, registry="other.example.com")["total"] == 0
        assert bundle_service.list_registry_images(db_session)["total"] == 6

        rows = db_session.query(RegistryImage).all()
        assert len(rows) == 6
        assert all(row.source == "catalog" and row.registry == registry for row in rows)

        # Second refresh: no duplicate rows, counts stable, fields consistent.
        result2 = asyncio.run(bundle_service.refresh_registry_cache(db_session))
        assert result2["errors"] == []
        assert result2["refreshed"] == 6
        assert result2["repositories"] == 3 and result2["registries_checked"] == 1
        assert result2["discovered_repositories"] == 3
        assert db_session.query(RegistryImage).count() == 6
        assert bundle_service.list_registries(db_session)["items"][0]["count"] == 6
        assert bundle_service.list_registry_images(db_session, registry=registry)["total"] == 6
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_refresh_discovers_only_configured_and_ignores_known_refs(db_session, monkeypatch, tmp_path):
    _base_settings(monkeypatch, tmp_path, managed="good.example.com, bad.example.com")
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_INSECURE", False)
    _task(db_session, source="known.example.com/team/app:v1", target="known.example.com/team/app:v2")
    _bundle(db_session, "known.example.com/team/bundle:1.0", name="known-bundle")
    skopeo_calls = _fake_skopeo(monkeypatch, {"known.example.com/team/app": ["v1", "v2", "v3"]})
    discovery_calls = _fake_discovery(
        monkeypatch,
        {
            "bad.example.com": CatalogDiscovery(
                registry="bad.example.com",
                errors=[{"registry": "bad.example.com", "error": "读取仓库目录 /v2/_catalog 失败（HTTP 401：需要认证）"}],
            ),
            "good.example.com": CatalogDiscovery(
                registry="good.example.com",
                repositories=["team/app", "team/new", "team/broken"],
                tags={"team/app": ["v1", "v2", "latest"], "team/new": ["latest", "v2"]},
                errors=[
                    {
                        "registry": "good.example.com",
                        "repository": "good.example.com/team/broken",
                        "error": "读取仓库 team/broken 的标签失败（HTTP 404：接口或仓库不存在）",
                    }
                ],
            ),
            "known.example.com": CatalogDiscovery(
                registry="known.example.com", repositories=["team/app"], tags={"team/app": ["v1", "v2", "v4"]}
            ),
        },
    )
    result = asyncio.run(bundle_service.refresh_registry_cache(db_session))
    assert skopeo_calls == []
    assert discovery_calls == ["good.example.com", "bad.example.com"]
    assert result["refreshed"] == 5
    assert result["repositories"] == 3
    assert result["registries_checked"] == 2
    assert result["discovered_repositories"] == 3
    assert len(result["errors"]) == 2
    assert {error["registry"] for error in result["errors"]} == {"bad.example.com", "good.example.com"}
    assert any(error.get("repository") == "good.example.com/team/broken" for error in result["errors"])

    rows = db_session.query(RegistryImage).all()
    assert len(rows) == 5
    assert {(row.registry, row.repository, row.tag, row.source) for row in rows} == {
        ("good.example.com", "team/app", "v1", "catalog"),
        ("good.example.com", "team/app", "v2", "catalog"),
        ("good.example.com", "team/app", "latest", "catalog"),
        ("good.example.com", "team/new", "latest", "catalog"),
        ("good.example.com", "team/new", "v2", "catalog"),
    }
    assert all(row.last_seen_at is not None for row in rows)

    registries = {item["id"]: item for item in bundle_service.list_registries(db_session)["items"]}
    assert set(registries) == {"good.example.com", "bad.example.com"}
    assert registries["good.example.com"]["count"] == 5
    assert registries["good.example.com"]["configured"] is True
    assert registries["good.example.com"]["source"] == "configured"
    assert registries["bad.example.com"]["count"] == 0
    assert registries["bad.example.com"]["source"] == "configured"
    assert "known.example.com" not in registries

    assert bundle_service.list_registry_images(db_session, registry="known.example.com")["total"] == 0
    good = bundle_service.list_registry_images(db_session, registry="good.example.com")
    assert good["total"] == 5
    assert all(entry["source"] == "catalog" for entry in good["items"])
    assert bundle_service.list_registry_images(db_session, registry="good.example.com", q="NEW")["total"] == 2
    assert bundle_service.list_registry_images(db_session, registry="good.example.com", q="absent")["total"] == 0
    assert bundle_service.list_registry_images(db_session)["total"] == 5

    result2 = asyncio.run(bundle_service.refresh_registry_cache(db_session))
    assert result2["refreshed"] == 5 and result2["repositories"] == 3
    assert result2["registries_checked"] == 2 and result2["discovered_repositories"] == 3
    assert db_session.query(RegistryImage).count() == 5
    assert bundle_service.list_registry_images(db_session)["total"] == 5


def test_refresh_catalog_failure_keeps_configured_registry_empty(db_session, monkeypatch, tmp_path):
    _base_settings(monkeypatch, tmp_path, managed="down.example.com, good.example.com")
    _task(db_session, source="down.example.com/team/app:v1", target="down.example.com/team/app:v2")
    skopeo_calls = _fake_skopeo(monkeypatch, {"down.example.com/team/app": ["v1", "v2", "v3"]})
    disconnect = httpx.ConnectError("connection refused")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "good.example.com" and request.url.path == "/v2/_catalog":
            return httpx.Response(200, json={"repositories": ["team/fresh"]})
        if request.url.host == "good.example.com" and request.url.path == "/v2/team/fresh/tags/list":
            return httpx.Response(200, json={"name": "team/fresh", "tags": ["latest"]})
        raise disconnect

    _discovery_via_transport(monkeypatch, httpx.MockTransport(handler))
    result = asyncio.run(bundle_service.refresh_registry_cache(db_session))
    assert skopeo_calls == []
    assert result["registries_checked"] == 2
    assert result["discovered_repositories"] == 1
    assert result["repositories"] == 1
    assert result["refreshed"] == 1
    down_errors = [e for e in result["errors"] if e.get("registry") == "down.example.com"]
    assert len(down_errors) == 1 and "ConnectError" in down_errors[0]["error"]
    assert not any(e.get("registry") == "good.example.com" for e in result["errors"])

    registries = {item["id"]: item for item in bundle_service.list_registries(db_session)["items"]}
    assert registries["down.example.com"]["count"] == 0
    assert registries["down.example.com"]["source"] == "configured"
    assert registries["good.example.com"]["count"] == 1
    assert bundle_service.list_registry_images(db_session, registry="down.example.com")["total"] == 0
    good = bundle_service.list_registry_images(db_session, registry="good.example.com")
    assert [(e["repository"], e["tag"], e["source"]) for e in good["items"]] == [("team/fresh", "latest", "catalog")]


def test_refresh_survives_unexpected_catalog_exception_without_known_fallback(db_session, monkeypatch, tmp_path):
    _base_settings(monkeypatch, tmp_path, managed="catalog.example.com, crash.example.com")
    _task(db_session, source="catalog.example.com/team/known:v1", target="crash.example.com/team/known:v1")
    _fake_discovery(
        monkeypatch,
        {
            "catalog.example.com": CatalogDiscovery(
                registry="catalog.example.com",
                repositories=["team/known"],
                tags={"team/known": ["v1", "v2"]},
            ),
            "crash.example.com": RuntimeError("catalog exploded"),
        },
    )
    result = asyncio.run(bundle_service.refresh_registry_cache(db_session))
    crash_errors = [e for e in result["errors"] if e.get("registry") == "crash.example.com" and "repository" not in e]
    assert len(crash_errors) == 1 and "RuntimeError" in crash_errors[0]["error"]
    assert result["refreshed"] == 2
    assert result["registries_checked"] == 2
    assert result["discovered_repositories"] == 1
    assert result["repositories"] == 1

    registries = {item["id"]: item for item in bundle_service.list_registries(db_session)["items"]}
    assert registries["crash.example.com"]["count"] == 0
    assert registries["crash.example.com"]["source"] == "configured"
    assert registries["catalog.example.com"]["count"] == 2
    rows = db_session.query(RegistryImage).all()
    assert {(row.registry, row.repository, row.tag, row.source) for row in rows} == {
        ("catalog.example.com", "team/known", "v1", "catalog"),
        ("catalog.example.com", "team/known", "v2", "catalog"),
    }


def test_refresh_with_explicit_registry_only_processes_configured_registry(db_session, monkeypatch, tmp_path):
    _base_settings(monkeypatch, tmp_path, managed="good.example.com, bad.example.com")
    _task(db_session, source="bad.example.com/team/app:v1", target="bad.example.com/team/app:v2")
    skopeo_calls = _fake_skopeo(monkeypatch, {"bad.example.com/team/app": ["v1", "v2"]})
    discovery_calls = _fake_discovery(
        monkeypatch,
        {
            "good.example.com": CatalogDiscovery(
                registry="good.example.com", repositories=["team/app"], tags={"team/app": ["latest"]}
            ),
            "bad.example.com": CatalogDiscovery(registry="bad.example.com", errors=[{"registry": "bad.example.com", "error": "HTTP 401"}]),
        },
    )
    result = asyncio.run(bundle_service.refresh_registry_cache(db_session, registry="good.example.com"))
    assert discovery_calls == ["good.example.com"]
    assert skopeo_calls == []
    assert result["registries_checked"] == 1 and result["discovered_repositories"] == 1
    assert result["refreshed"] == 1 and result["repositories"] == 1 and result["errors"] == []
    registries = {item["id"]: item for item in bundle_service.list_registries(db_session)["items"]}
    assert registries["good.example.com"]["count"] == 1
    assert registries["bad.example.com"]["count"] == 0
    assert bundle_service.list_registry_images(db_session, registry="bad.example.com")["total"] == 0

    discovery_calls.clear()
    result2 = asyncio.run(bundle_service.refresh_registry_cache(db_session, registry="https://GOOD.example.com/"))
    assert discovery_calls == ["good.example.com"]
    assert result2["refreshed"] == 1 and result2["errors"] == []
    assert db_session.query(RegistryImage).filter(RegistryImage.registry == "good.example.com").count() == 1

    discovery_calls.clear()
    result3 = asyncio.run(bundle_service.refresh_registry_cache(db_session, registry="known.example.com"))
    assert discovery_calls == [] and result3["registries_checked"] == 0 and result3["errors"] == []


def test_refresh_persists_harbor_tag_details(db_session, monkeypatch, tmp_path):
    _base_settings(monkeypatch, tmp_path, managed="harbor.example.com")
    _fake_discovery(
        monkeypatch,
        {
            "harbor.example.com": CatalogDiscovery(
                registry="harbor.example.com",
                repositories=["library/alpine"],
                tags={"library/alpine": ["3.20"]},
                tag_details={
                    "library/alpine": {
                        "3.20": {"digest": "sha256:a", "size_bytes": 123456, "platforms": ["linux/amd64"]}
                    }
                },
            )
        },
    )
    result = asyncio.run(bundle_service.refresh_registry_cache(db_session))
    assert result["errors"] == []
    row = db_session.query(RegistryImage).one()
    assert row.digest == "sha256:a"
    assert row.size_bytes == 123456
    assert json.loads(row.platforms_json) == ["linux/amd64"]
    listing = bundle_service.list_registry_images(db_session, registry="harbor.example.com")
    item = listing["items"][0]
    assert item["digest"] == "sha256:a" and item["size_bytes"] == 123456 and item["platforms"] == ["linux/amd64"]


# ── API contract ───────────────────────────────────────────────


def test_refresh_api_returns_new_fields_and_browser_lists_catalog(client, db_session, monkeypatch, tmp_path):
    _base_settings(monkeypatch, tmp_path, managed="good.example.com")
    _task(db_session, source="known.example.com/team/app:v1", target="known.example.com/team/app:v2")
    skopeo_calls = _fake_skopeo(monkeypatch, {"known.example.com/team/app": ["v1", "v2"]})
    discovery_calls = _fake_discovery(
        monkeypatch,
        {
            "good.example.com": CatalogDiscovery(
                registry="good.example.com",
                repositories=["models/qwen"],
                tags={"models/qwen": ["latest", "v1"]},
            ),
            "known.example.com": CatalogDiscovery(registry="known.example.com", repositories=["should/not"], tags={"should/not": ["x"]}),
        },
    )
    response = client.post("/api/registries/refresh")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"refreshed", "errors", "repositories", "registries_checked", "discovered_repositories", "skipped_known_repositories", "excluded_repositories"}
    assert payload["skipped_known_repositories"] == 0
    assert payload["excluded_repositories"] == 0
    assert payload["refreshed"] == 2
    assert payload["errors"] == []
    assert payload["repositories"] == 1
    assert payload["registries_checked"] == 1
    assert payload["discovered_repositories"] == 1
    assert discovery_calls == ["good.example.com"]
    assert skopeo_calls == []

    registries = client.get("/api/registries").json()
    by_id = {item["id"]: item for item in registries["items"]}
    assert registries["total"] == 1
    assert set(by_id) == {"good.example.com"}
    assert by_id["good.example.com"]["count"] == 2
    assert by_id["good.example.com"]["source"] == "configured"
    assert by_id["good.example.com"]["configured"] is True
    assert "known.example.com" not in by_id

    images = client.get("/api/registries/good.example.com/images").json()
    assert images["registry"] == "good.example.com" and images["total"] == 2
    assert [(item["repository"], item["tag"], item["source"]) for item in images["items"]] == [
        ("models/qwen", "latest", "catalog"),
        ("models/qwen", "v1", "catalog"),
    ]
    filtered = client.get("/api/registries/good.example.com/images", params={"q": "qwen"}).json()
    assert filtered["total"] == 2 and filtered["registry"] == "good.example.com"
    assert client.get("/api/registries/good.example.com/images", params={"q": "nope"}).json()["total"] == 0
    assert client.get("/api/registries/known.example.com/images").json()["total"] == 0

    discovery_calls.clear()
    scoped = client.post("/api/registries/refresh", params={"registry": "good.example.com"})
    assert scoped.status_code == 200
    scoped_payload = scoped.json()
    assert discovery_calls == ["good.example.com"]
    assert scoped_payload["registries_checked"] == 1
    assert scoped_payload["discovered_repositories"] == 1
    assert scoped_payload["refreshed"] == 2
    assert scoped_payload["repositories"] == 1
    assert scoped_payload["errors"] == []


def test_harbor_cache_repositories_are_excluded_by_default(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_EXCLUDE_REPOSITORIES", "*/cache")
    artifact_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode("ascii").split("?", 1)[0]
        if path == "/v2/_catalog":
            return httpx.Response(404, json={})
        if path == "/api/v2.0/systeminfo":
            return httpx.Response(200, json={"harbor_version": "v2.10.0"})
        if path == "/api/v2.0/projects":
            return httpx.Response(200, json=[{"name": "library"}])
        if path == "/api/v2.0/projects/library/repositories":
            return httpx.Response(
                200,
                json=[
                    {"name": "library/alpine"},
                    {"name": "library/build/cache"},
                    {"name": "library/app-cache"},
                ],
            )
        if path.endswith("/artifacts"):
            artifact_paths.append(path)
            if path == "/api/v2.0/projects/library/repositories/build%252Fcache/artifacts":
                return httpx.Response(200, json=[{"tags": [{"name": "a" * 64}]}])
            return httpx.Response(200, json=[{"tags": [{"name": "latest"}]}])
        return httpx.Response(404, json={})

    result = asyncio.run(registry_catalog.discover_registry("harbor.example.com", transport=httpx.MockTransport(handler)))
    assert result.repositories == ["library/alpine", "library/app-cache"]
    assert result.tags == {"library/alpine": ["latest"], "library/app-cache": ["latest"]}
    assert result.excluded_repositories == 1
    assert result.errors == []
    assert not any("build%252Fcache" in path for path in artifact_paths)

    # Explicit empty configuration disables filtering (same semantics as Argus).
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_EXCLUDE_REPOSITORIES", "")
    result2 = asyncio.run(registry_catalog.discover_registry("harbor.example.com", transport=httpx.MockTransport(handler)))
    assert result2.repositories == ["library/alpine", "library/build/cache", "library/app-cache"]
    assert result2.excluded_repositories == 0
    assert "library/build/cache" in result2.tags and result2.tags["library/build/cache"] == ["a" * 64]


# ── Bundle timestamps (naive UTC -> aware ISO) ────────────────


def test_discover_harbor_projects_repositories_and_artifact_tags(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "harbor.example.com"
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        raw_path = request.url.raw_path.decode("ascii").split("?", 1)[0]
        seen.append(raw_path)
        if raw_path == "/v2/_catalog":
            # Harbor commonly does not expose a usable registry catalog.
            return httpx.Response(404, json={"errors": [{"code": "NOT_FOUND"}]})
        if raw_path == "/api/v2.0/systeminfo":
            return httpx.Response(200, json={"harbor_version": "v2.10.0", "auth_mode": "db_auth"})
        if raw_path == "/api/v2.0/projects":
            page = request.url.params.get("page")
            if page == "1":
                return httpx.Response(200, json=[{"name": "library", "project_id": 1}, {"name": "team", "project_id": 2}])
            return httpx.Response(200, json=[])
        if raw_path == "/api/v2.0/projects/library/repositories":
            if request.url.params.get("page") == "1":
                return httpx.Response(200, json=[{"name": "library/alpine"}, {"name": "library/org/app"}])
            return httpx.Response(200, json=[])
        if raw_path == "/api/v2.0/projects/team/repositories":
            return httpx.Response(200, json=[{"name": "team/vllm-ascend"}])
        if raw_path == "/api/v2.0/projects/library/repositories/alpine/artifacts":
            return httpx.Response(
                200,
                json=[
                    {
                        "digest": "sha256:a",
                        "size": 123456,
                        "extra_attrs": {"os": "linux", "architecture": "amd64"},
                        "tags": [{"name": "3.20"}, {"name": "latest"}],
                    },
                    {"digest": "sha256:b", "tags": [{"name": "latest"}, {"name": "bad tag!"}]},
                ],
            )
        if raw_path == "/api/v2.0/projects/library/repositories/org%252Fapp/artifacts":
            return httpx.Response(200, json=[{"digest": "sha256:c", "tags": [{"name": "v1"}]}])
        if raw_path == "/api/v2.0/projects/team/repositories/vllm-ascend/artifacts":
            return httpx.Response(200, json=[{"digest": "sha256:d", "tags": [{"name": "v0.9.2"}]}])
        return httpx.Response(404, json={})

    result = asyncio.run(registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler)))
    assert result.errors == []
    assert result.repositories == ["library/alpine", "library/org/app", "team/vllm-ascend"]
    assert result.tags == {
        "library/alpine": ["3.20", "latest"],
        "library/org/app": ["v1"],
        "team/vllm-ascend": ["v0.9.2"],
    }
    assert result.tag_details["library/alpine"]["3.20"] == {
        "digest": "sha256:a",
        "size_bytes": 123456,
        "platforms": ["linux/amd64"],
    }
    assert result.base_url == "https://harbor.example.com"
    assert seen[0] == "/v2/_catalog" and "/api/v2.0/systeminfo" in seen
    assert any(path.endswith("/org%252Fapp/artifacts") for path in seen)
    assert any(request_path == "/api/v2.0/projects/library/repositories" for request_path in seen)


def test_discover_harbor_respects_tag_repository_cap_and_reports_project_errors(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_MAX_TAG_REPOSITORIES", 1)
    artifact_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        raw_path = request.url.raw_path.decode("ascii").split("?", 1)[0]
        if raw_path == "/v2/_catalog":
            return httpx.Response(404, json={})
        if raw_path == "/api/v2.0/systeminfo":
            return httpx.Response(200, json={"harbor_version": "v2.10.0"})
        if raw_path == "/api/v2.0/projects":
            return httpx.Response(200, json=[{"name": "library"}, {"name": "private"}])
        if raw_path == "/api/v2.0/projects/library/repositories":
            return httpx.Response(200, json=[{"name": "library/alpine"}, {"name": "library/nginx"}])
        if raw_path == "/api/v2.0/projects/private/repositories":
            return httpx.Response(401, json={"errors": [{"code": "UNAUTHORIZED"}]})
        if raw_path.endswith("/artifacts"):
            artifact_paths.append(raw_path)
            return httpx.Response(200, json=[{"tags": [{"name": "latest"}]}])
        return httpx.Response(404, json={})

    result = asyncio.run(registry_catalog.discover_registry("harbor.example.com", transport=httpx.MockTransport(handler)))
    assert result.repositories == ["library/alpine", "library/nginx"]
    assert result.tags == {"library/alpine": ["latest"]}
    assert len(artifact_paths) == 1
    assert any(error.get("registry") == "harbor.example.com" and "HTTP 401" in error.get("error", "") for error in result.errors)


def test_discover_harbor_uses_basic_credentials_from_auth_file(tmp_path, monkeypatch):
    _base_settings(monkeypatch, tmp_path)
    host = "harbor.example.com"
    _auth_file(tmp_path, monkeypatch, {"auths": {host: {"auth": _b64("robot:secret")}}})
    authorizations: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        authorizations.append(request.headers.get("authorization", ""))
        path = request.url.raw_path.decode("ascii").split("?", 1)[0]
        if path == "/v2/_catalog":
            return httpx.Response(401, json={})
        if path == "/api/v2.0/systeminfo":
            return httpx.Response(200, json={"harbor_version": "v2.10.0"})
        if path == "/api/v2.0/projects":
            return httpx.Response(200, json=[{"name": "library"}])
        if path == "/api/v2.0/projects/library/repositories":
            return httpx.Response(200, json=[{"name": "library/alpine"}])
        if path.endswith("/alpine/artifacts"):
            return httpx.Response(200, json=[{"tags": [{"name": "latest"}]}])
        return httpx.Response(404, json={})

    result = asyncio.run(registry_catalog.discover_registry(host, transport=httpx.MockTransport(handler)))
    assert result.errors == []
    assert result.tags == {"library/alpine": ["latest"]}
    expected = "Basic " + _b64("robot:secret")
    assert authorizations and all(value == expected for value in authorizations)


def test_bundle_to_dict_marks_naive_utc_and_keeps_aware_offsets():
    naive = ImageBundle(
        bundle_name="naive-bundle",
        source_ref="quay.io/ascend/vllm-ascend:v1",
        manifest_digest="sha256:abc",
        platforms_json=json.dumps(["linux/amd64"]),
        size_bytes=123,
        state="exported",
        blobs=2,
        created_at=datetime(2026, 1, 2, 1, 5, 0),
        finished_at=datetime(2026, 1, 2, 1, 6, 30),
    )
    data = bundle_service.bundle_to_dict(naive)
    assert data["created_at"] == "2026-01-02T01:05:00+00:00"
    assert data["finished_at"] == "2026-01-02T01:06:30+00:00"
    assert datetime.fromisoformat(data["created_at"]).utcoffset() == timedelta(0)
    assert datetime.fromisoformat(data["finished_at"]).tzinfo is not None

    aware = ImageBundle(
        bundle_name="aware-bundle",
        source_ref="quay.io/ascend/vllm-ascend:v1",
        state="exported",
        created_at=datetime(2026, 1, 2, 9, 5, 0, tzinfo=timezone(timedelta(hours=8))),
        finished_at=None,
    )
    aware_data = bundle_service.bundle_to_dict(aware)
    assert aware_data["created_at"] == "2026-01-02T09:05:00+08:00"
    assert aware_data["finished_at"] is None


def test_bundle_timestamps_from_db_and_api_carry_utc_offset(db_session, client):
    db_session.add(
        ImageBundle(
            bundle_name="local-naive-bundle",
            source_ref="quay.io/ascend/vllm-ascend:v1",
            state="exported",
            created_at=datetime(2026, 1, 2, 1, 5, 0),
            finished_at=datetime(2026, 1, 2, 1, 6, 30),
        )
    )
    db_session.commit()
    # SQLite returns naive datetimes even though they were written as UTC.
    row = db_session.query(ImageBundle).filter(ImageBundle.bundle_name == "local-naive-bundle").one()
    assert row.created_at.tzinfo is None
    listed = bundle_service.list_bundles(db_session)
    assert listed["items"][0]["created_at"] == "2026-01-02T01:05:00+00:00"
    assert listed["items"][0]["finished_at"] == "2026-01-02T01:06:30+00:00"

    response = client.get("/api/images/bundles")
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["created_at"] == "2026-01-02T01:05:00+00:00"
    assert item["finished_at"] == "2026-01-02T01:06:30+00:00"
    detail = client.get(f"/api/images/bundles/{item['id']}").json()
    assert detail["created_at"] == "2026-01-02T01:05:00+00:00"
    assert detail["finished_at"] == "2026-01-02T01:06:30+00:00"
