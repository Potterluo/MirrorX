"""Tests for image search: providers, reference parsing, Registry v2 helpers, APIs."""

from __future__ import annotations

import base64
import json
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from aiohttp import web

from app.config import settings
from app.core.errors import MirrorXError
from app.features.images import providers, registry, service
from app.features.images.config import (
    CustomRegistrySpec,
    SearchProviderSpec,
    get_mirrors,
    get_search_providers,
)
from app.features.images.providers import ProviderError
from app.features.images.registry import (
    ManifestCheck,
    RegistryAccessError,
    RegistryEndpoint,
    build_locations,
    check_manifest,
    fetch_catalog,
    fetch_tags,
    resolve_reference,
)
from app.features.images.schemas import ImageSearchItem


# ── Reference parsing and configuration ──────────────────────


class TestReferenceResolution:
    def test_official_short_name_gets_library_prefix(self):
        resolved = resolve_reference("nginx")
        assert resolved.reference == "docker.io/library/nginx"
        assert resolved.path == "library/nginx"
        assert resolved.upstream == "dockerhub"
        assert resolved.tag is None

    def test_reference_with_tag(self):
        resolved = resolve_reference("docker.io/library/nginx:1.27-alpine")
        assert resolved.reference == "docker.io/library/nginx"
        assert resolved.tag == "1.27-alpine"

    def test_docker_hub_host_aliases_normalized(self):
        for raw in ("registry-1.docker.io/library/redis:7", "index.docker.io/redis:7", "docker.io/redis:7"):
            resolved = resolve_reference(raw)
            assert resolved.reference == "docker.io/library/redis"
            assert resolved.tag == "7"

    def test_mirror_host_alias_is_resolved_to_upstream(self):
        resolved = resolve_reference("docker.1ms.run/nginx")
        assert resolved.reference == "docker.io/library/nginx"
        ids = [location.id for location in build_locations(resolved)]
        assert ids[0] == "docker.io"
        assert "docker-1ms" in ids
        direct = build_locations(resolved)[0]
        assert direct.probe_host == "registry-1.docker.io"
        assert any(loc.registry == "docker.1ms.run" and loc.image_ref(resolved.path) == "docker.1ms.run/library/nginx" for loc in build_locations(resolved))

    def test_quay_and_ghcr(self):
        assert resolve_reference("quay.io/prometheus/prometheus:latest").upstream == "quay"
        ghcr = resolve_reference("ghcr.io/astral-sh/uv")
        assert ghcr.reference == "ghcr.io/astral-sh/uv"
        assert ghcr.upstream == "ghcr"

    @pytest.mark.parametrize(
        "raw",
        ["", "   ", "nginx@" + "sha256:" + "a" * 64, "https://docker.io/library/nginx", "nginx/../bad", "nginx//bad"],
    )
    def test_invalid_references_raise_domain_error(self, raw):
        with pytest.raises(MirrorXError) as exc_info:
            resolve_reference(raw)
        assert exc_info.value.code in {"INVALID_IMAGE_REFERENCE", "INVALID_IMAGE_TAG"}
        assert exc_info.value.status_code == 400

    def test_unsupported_registry_rejected(self):
        with pytest.raises(MirrorXError) as exc_info:
            resolve_reference("evil.example.com/team/app")
        assert exc_info.value.code == "UNSUPPORTED_IMAGE_REGISTRY"
        assert exc_info.value.status_code == 400

    def test_uppercase_path_is_normalized(self):
        assert resolve_reference("docker.io/UPPER/Image").reference == "docker.io/upper/image"

    def test_invalid_tag_rejected(self):
        with pytest.raises(MirrorXError) as exc_info:
            resolve_reference("nginx:bad tag")
        assert exc_info.value.code == "INVALID_IMAGE_REFERENCE"

    def test_custom_registry_becomes_searchable(self):
        custom_json = json.dumps(
            [{"id": "harbor", "name": "内部 Harbor", "registry": "harbor.example.com", "tls_verify": False}]
        )
        with patch.object(settings, "IMAGE_SEARCH_REGISTRIES", custom_json):
            specs = get_search_providers()
            assert any(spec.id == "registry-harbor" and spec.registry == "harbor.example.com" for spec in specs)
            resolved = resolve_reference("harbor.example.com/team/app:v1")
            assert resolved.reference == "harbor.example.com/team/app"
            assert resolved.upstream == "registry-harbor"
            locations = build_locations(resolved)
            assert len(locations) == 1
            assert locations[0].scheme == "https"
            assert locations[0].tls_verify is False


class TestMirrorConfig:
    def test_default_mirrors_cover_all_three_upstreams(self):
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", ""):
            mirrors = get_mirrors()
        assert {mirror.upstream for mirror in mirrors} == {"dockerhub", "quay", "ghcr"}
        assert len({mirror.id for mirror in mirrors}) == len(mirrors)
        # 轩辕's pull mirror currently returns 403; keep it out of default
        # download/probe mirrors while retaining its search provider below.
        assert "docker-xuanyuan" not in {mirror.id for mirror in mirrors}
        by_id = {mirror.id: mirror for mirror in mirrors}
        for mirror_id, host in {
            "gh-proxy": "gh-proxy.org",
            "gh-proxy-v4": "v4.gh-proxy.org",
            "gh-proxy-v6": "v6.gh-proxy.org",
            "gh-proxy-cdn": "cdn.gh-proxy.org",
        }.items():
            assert by_id[mirror_id].upstream == "dockerhub"
            assert by_id[mirror_id].registry == host
            assert by_id[mirror_id].prefix == "docker"
            assert by_id[mirror_id].auto_select is False
        assert by_id["docker-1ms"].auto_select is True

    def test_custom_mirror_json(self):
        raw = json.dumps(
            [
                {"id": "my-hub", "name": "My Hub", "upstream": "dockerhub", "registry": "mirror.internal:5000", "scheme": "http"},
                {"id": "bad", "upstream": "other", "registry": "x.example.com"},
                {"id": "my-hub", "upstream": "quay", "registry": "quay.example.com"},
            ]
        )
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", raw):
            mirrors = get_mirrors()
        assert [mirror.id for mirror in mirrors] == ["my-hub"]
        assert mirrors[0].scheme == "http"
        assert mirrors[0].registry == "mirror.internal:5000"

    def test_custom_mirror_prefix_can_select_a_different_path_on_same_host(self):
        raw = json.dumps(
            [
                {"id": "hub-a", "upstream": "dockerhub", "registry": "proxy.example.com", "prefix": "docker"},
                {"id": "hub-b", "upstream": "dockerhub", "registry": "proxy.example.com", "prefix": "hub"},
            ]
        )
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", raw):
            mirrors = get_mirrors()
        assert [(mirror.id, mirror.prefix) for mirror in mirrors] == [
            ("hub-a", "docker"),
            ("hub-b", "hub"),
        ]
        assert all(mirror.auto_select for mirror in mirrors)

    def test_gh_proxy_locations_include_prefix_in_image_reference(self):
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", ""):
            locations = build_locations(resolve_reference("nginx"))
        by_id = {location.id: location for location in locations}
        assert by_id["gh-proxy"].prefix == "docker"
        assert by_id["gh-proxy"].image_ref("library/nginx", "latest") == (
            "gh-proxy.org/docker/library/nginx:latest"
        )
        assert by_id["gh-proxy-v4"].image_ref("library/nginx", "latest") == (
            "v4.gh-proxy.org/docker/library/nginx:latest"
        )

    async def test_check_manifest_uses_mirror_path_prefix(self):
        endpoint = RegistryEndpoint(
            id="gh-proxy",
            name="gh-proxy",
            kind="mirror",
            registry="gh-proxy.org",
            probe_host="gh-proxy.org",
            upstream="dockerhub",
            prefix="docker",
        )
        mocked = AsyncMock(
            return_value=registry.HttpResult(
                status=200,
                headers={
                    "Docker-Content-Digest": "sha256:ok",
                    "Content-Type": "application/vnd.oci.image.manifest.v1+json",
                },
                body=b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json","config":{},"layers":[]}',
            )
        )
        with patch.object(registry, "_request_with_auth", new=mocked):
            result = await check_manifest(object(), endpoint, "library/nginx", "latest", 2.0)
        assert result.available is True
        assert mocked.await_args.args[3] == (
            "https://gh-proxy.org/v2/docker/library/nginx/manifests/latest"
        )
        assert mocked.await_args.args[2] == "GET"
        assert mocked.await_args.kwargs["path"] == "docker/library/nginx"

    async def test_fetch_tags_keeps_path_prefix_in_pagination_links(self):
        endpoint = RegistryEndpoint(
            id="gh-proxy",
            name="gh-proxy",
            kind="mirror",
            registry="gh-proxy.org",
            probe_host="gh-proxy.org",
            upstream="dockerhub",
            prefix="docker",
        )
        mocked = AsyncMock(
            side_effect=[
                registry.HttpResult(
                    status=200,
                    headers={"Link": '</v2/library/nginx/tags/list?last=a&n=1000>; rel="next"'},
                    body=json.dumps({"tags": ["latest", "a"]}).encode(),
                ),
                registry.HttpResult(
                    status=200,
                    headers={},
                    body=json.dumps({"tags": ["b"]}).encode(),
                ),
            ]
        )
        with patch.object(registry, "_request_with_auth", new=mocked):
            tags, truncated = await fetch_tags(
                object(), endpoint, "library/nginx", 2.0, page_size=1000
            )
        assert tags == ["latest", "a", "b"]
        assert truncated is False
        assert mocked.await_args_list[0].args[3] == (
            "https://gh-proxy.org/v2/docker/library/nginx/tags/list"
        )
        assert mocked.await_args_list[1].args[3] == (
            "https://gh-proxy.org/v2/docker/library/nginx/tags/list?last=a&n=1000"
        )
        assert mocked.await_args_list[1].kwargs["path"] == "docker/library/nginx"

    def test_none_disables_mirrors(self):
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", "none"):
            assert get_mirrors() == []

    def test_invalid_json_is_ignored(self):
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", "[not json"):
            assert get_mirrors() == []

    def test_default_search_providers_include_proxy_search_and_aityp(self):
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", ""):
            specs = get_search_providers()
        ids = [spec.id for spec in specs]
        assert ids[:3] == ["dockerhub", "quay", "ghcr"]
        assert "proxy-docker-1ms" in ids
        assert "proxy-docker-xuanyuan" in ids
        assert "aityp" in ids
        by_id = {spec.id: spec for spec in specs}
        one_ms = by_id["proxy-docker-1ms"]
        assert one_ms.kind == "proxy"
        assert one_ms.api_host == "docker.1ms.run"
        assert one_ms.registry == "docker.io"
        assert by_id["proxy-docker-xuanyuan"].api_host == "docker.xuanyuan.run"
        assert "仅搜索" in by_id["proxy-docker-xuanyuan"].description
        assert by_id["aityp"].kind == "aityp"

    def test_xuanyuan_is_search_only_and_not_a_download_location(self):
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", ""):
            mirrors = get_mirrors()
            providers = {spec.id: spec for spec in get_search_providers()}
            locations = build_locations(resolve_reference("nginx"))
        assert "docker-xuanyuan" not in {mirror.id for mirror in mirrors}
        assert all("xuanyuan" not in location.id for location in locations)
        assert all("xuanyuan" not in location.registry for location in locations)
        assert "proxy-docker-xuanyuan" in providers
        assert providers["proxy-docker-xuanyuan"].api_host == "docker.xuanyuan.run"

        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", "none"):
            assert "proxy-docker-xuanyuan" not in {
                spec.id for spec in get_search_providers()
            }

    def test_custom_mirror_search_is_opt_in(self):
        raw = json.dumps(
            [
                {
                    "id": "my-hub",
                    "name": "My Hub",
                    "upstream": "dockerhub",
                    "registry": "mirror.internal:5000",
                    "scheme": "http",
                    "search": True,
                    "search_name": "My Search",
                }
            ]
        )
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", raw):
            proxy = next(spec for spec in get_search_providers() if spec.id == "proxy-my-hub")
        assert proxy.name == "My Search"
        assert proxy.api_host == "mirror.internal:5000"
        assert proxy.api_scheme == "http"
        with patch.object(settings, "IMAGE_SEARCH_MIRRORS", "none"):
            assert not any(spec.kind == "proxy" for spec in get_search_providers())

    def test_public_sources_can_be_disabled_for_intranet(self):
        with patch.object(settings, "IMAGE_SEARCH_PUBLIC_SOURCES", False), \
             patch.object(settings, "IMAGE_SEARCH_MIRRORS", ""):
            ids = [spec.id for spec in get_search_providers()]
        assert "dockerhub" not in ids
        assert "quay" not in ids
        assert "ghcr" not in ids
        assert "aityp" not in ids
        assert "proxy-docker-1ms" in ids

        with patch.object(settings, "IMAGE_SEARCH_PUBLIC_SOURCES", False), \
             patch.object(settings, "IMAGE_SEARCH_MIRRORS", "none"):
            assert get_search_providers() == []

    def test_disabled_public_sources_still_resolve_builtin_references(self):
        with patch.object(settings, "IMAGE_SEARCH_PUBLIC_SOURCES", False), \
             patch.object(settings, "IMAGE_SEARCH_MIRRORS", "none"):
            resolved = resolve_reference("nginx:latest")
            locations = build_locations(resolved)
        assert resolved.reference == "docker.io/library/nginx"
        assert [location.id for location in locations] == ["docker.io"]
        assert locations[0].tls_verify is True

    def test_tls_verify_setting_applies_to_locations_and_mirrors(self):
        raw = json.dumps(
            [
                {
                    "id": "my-hub",
                    "upstream": "dockerhub",
                    "registry": "mirror.internal:5000",
                    "scheme": "http",
                }
            ]
        )
        with patch.object(settings, "IMAGE_SEARCH_TLS_VERIFY", False), \
             patch.object(settings, "IMAGE_SEARCH_MIRRORS", raw):
            locations = build_locations(resolve_reference("nginx"))
        assert locations
        assert all(location.tls_verify is False for location in locations)
        with patch.object(settings, "IMAGE_SEARCH_TLS_VERIFY", True), \
             patch.object(settings, "IMAGE_SEARCH_MIRRORS", raw):
            locations = build_locations(resolve_reference("nginx"))
        assert all(location.tls_verify is True for location in locations)


# ── Provider parsers ──────────────────────────────────────────


class TestProviderParsers:
    async def test_dockerhub_search_maps_official_and_community(self):
        payload = {
            "count": 250,
            "next": "https://hub.docker.com/v2/search/repositories/?page=2",
            "results": [
                {
                    "repo_name": "nginx",
                    "short_description": "<b>Official</b> build of Nginx.",
                    "star_count": 21450,
                    "pull_count": 13753555081,
                    "is_official": True,
                },
                {
                    "repo_name": "nginx/nginx-ingress",
                    "short_description": "NGINX Ingress",
                    "star_count": 12,
                    "pull_count": 34,
                    "is_official": False,
                },
            ],
        }
        with patch.object(providers, "_get_body", new=AsyncMock(return_value=json.dumps(payload).encode())):
            result = await providers.search_dockerhub(object(), "nginx", 1, 2, 3.0)
        assert result.total == 250
        assert result.has_more is True
        first = result.items[0]
        assert first.reference == "docker.io/library/nginx"
        assert first.repository == "library/nginx"
        assert first.name == "nginx"
        assert first.official is True
        assert first.url == "https://hub.docker.com/_/nginx"
        assert first.description == "Official build of Nginx."
        assert first.pulls == 13753555081
        second = result.items[1]
        assert second.reference == "docker.io/nginx/nginx-ingress"
        assert second.official is False
        assert second.url == "https://hub.docker.com/r/nginx/nginx-ingress"

    async def test_quay_search_parses_namespace_objects(self):
        payload = {
            "results": [
                {
                    "namespace": {"name": "prometheus", "title": "org"},
                    "name": "prometheus",
                    "description": "<p>Prometheus <b>monitoring</b></p>\n\nMore text",
                },
                {"namespace": "team", "name": "custom-app", "description": None},
            ],
            "has_additional": True,
        }
        with patch.object(providers, "_get_body", new=AsyncMock(return_value=json.dumps(payload).encode())):
            result = await providers.search_quay(object(), "prometheus", 1, 10, 3.0)
        assert result.has_more is True
        assert result.total is None
        assert [item.reference for item in result.items] == [
            "quay.io/prometheus/prometheus",
            "quay.io/team/custom-app",
        ]
        assert result.items[0].description == "Prometheus monitoring More text"
        assert result.items[0].url == "https://quay.io/repository/prometheus/prometheus"

    async def test_ghcr_search_parses_embedded_json_and_filters_container(self):
        embedded = {
            "payload": {
                "blackbirdSearchRoute": {
                    "result_count": 33,
                    "page_count": 4,
                    "results": [
                        {
                            "name": "uv",
                            "package_url": "/orgs/astral-sh/packages/container/package/uv",
                            "source": {
                                "namespace": "astral-sh",
                                "name": "uv",
                                "package_type": "container",
                                "summary": "Fast Python package manager",
                                "downloads": 870831446,
                                "updated_at": "2026-12-01T00:00:00Z",
                                "versions": [
                                    {"version": "0.9.10", "latest": True},
                                    {"version": "0.9.9"},
                                ],
                            },
                        },
                        {
                            "name": "not-a-container",
                            "source": {"namespace": "astral-sh", "name": "npm-pkg", "package_type": "npm"},
                        },
                    ],
                }
            }
        }
        html = (
            "<html><head><title>Package search results</title></head><body>"
            '<script type="application/json" data-target="react-app.embeddedData">'
            + json.dumps(embedded)
            + "</script></body></html>"
        )
        with patch.object(providers, "_get_body", new=AsyncMock(return_value=html.encode())):
            result = await providers.search_ghcr(object(), "owner:astral-sh", 1, 10, 3.0)
        assert result.total == 33
        assert result.has_more is True
        assert len(result.items) == 1
        item = result.items[0]
        assert item.reference == "ghcr.io/astral-sh/uv"
        assert item.latest_tag == "0.9.10"
        assert item.pulls == 870831446
        assert item.url == "https://github.com/orgs/astral-sh/packages/container/package/uv"

    async def test_ghcr_missing_embedded_data_is_error(self):
        with patch.object(providers, "_get_body", new=AsyncMock(return_value=b"<html>changed</html>")):
            with pytest.raises(ProviderError, match="结构异常"):
                await providers.search_ghcr(object(), "nginx", 1, 10, 3.0)

    async def test_dockerhub_tags_api_recent_first_payload(self):
        payload = {
            "count": 2,
            "next": None,
            "results": [{"name": "latest"}, {"name": "1.30.9"}],
        }
        with patch.object(providers, "_get_body", new=AsyncMock(return_value=json.dumps(payload).encode())):
            tags, truncated = await providers.fetch_dockerhub_tags(object(), "library/nginx", 3.0)
        assert tags == ["latest", "1.30.9"]
        assert truncated is False

    async def test_dockerhub_tags_fetches_all_pages(self):
        count = 205
        requested_pages: list[int] = []

        async def fake_get_body(session, url, *, params, headers, timeout, provider_name):
            page = int(params["page"])
            requested_pages.append(page)
            start = (page - 1) * providers.DOCKERHUB_TAG_PAGE_SIZE
            end = min(start + providers.DOCKERHUB_TAG_PAGE_SIZE, count)
            return json.dumps(
                {
                    "count": count,
                    "next": "https://hub.docker.com/next" if end < count else None,
                    "results": [{"name": f"v{i}"} for i in range(start, end)],
                }
            ).encode()

        with patch.object(providers, "DOCKERHUB_TAG_PAGE_SIZE", 100), \
             patch.object(providers, "_get_body", side_effect=fake_get_body):
            tags, truncated = await providers.fetch_dockerhub_tags(object(), "library/big", 3.0)
        assert len(tags) == 205
        assert len(set(tags)) == 205
        assert tags[0] == "v0" and tags[-1] == "v204"
        assert truncated is False
        assert sorted(requested_pages) == [1, 2, 3]

    async def test_dockerhub_tags_reports_truncation_only_at_safety_cap(self):
        count = 300

        async def fake_get_body(session, url, *, params, headers, timeout, provider_name):
            page = int(params["page"])
            start = (page - 1) * 100
            end = min(start + 100, count)
            return json.dumps(
                {
                    "count": count,
                    "next": "https://hub.docker.com/next" if end < count else None,
                    "results": [{"name": f"v{i}"} for i in range(start, end)],
                }
            ).encode()

        with patch.object(providers, "MAX_IMAGE_TAGS", 150), \
             patch.object(providers, "DOCKERHUB_TAG_PAGE_SIZE", 100), \
             patch.object(providers, "_get_body", side_effect=fake_get_body):
            tags, truncated = await providers.fetch_dockerhub_tags(object(), "library/big", 3.0)
        assert len(tags) == 150
        assert truncated is True

    async def test_proxy_search_parses_docker_v1_results(self):
        payload = {
            "num_pages": 5,
            "num_results": 12,
            "page": 2,
            "page_size": 3,
            "results": [
                {
                    "name": "nginx",
                    "description": "Official build of Nginx.",
                    "pull_count": 123,
                    "star_count": 9,
                    "is_official": True,
                },
                {
                    "name": "nginx/nginx-ingress",
                    "description": "Ingress Controller",
                    "pull_count": 5,
                    "star_count": 1,
                    "is_official": False,
                },
            ],
        }
        spec = SearchProviderSpec(
            id="proxy-docker-1ms",
            name="1ms 镜像搜索",
            kind="proxy",
            registry="docker.io",
            api_host="docker.1ms.run",
        )
        mocked = AsyncMock(return_value=json.dumps(payload).encode())
        with patch.object(providers, "_get_body", new=mocked):
            result = await providers.search_proxy_dockerhub(object(), spec, "nginx", 2, 3, 3.0)
        assert result.total == 12
        assert result.has_more is True
        assert [item.reference for item in result.items] == [
            "docker.io/library/nginx",
            "docker.io/nginx/nginx-ingress",
        ]
        first = result.items[0]
        assert first.source == "proxy-docker-1ms"
        assert first.source_name == "1ms 镜像搜索"
        assert first.official is True
        assert first.url == "https://hub.docker.com/_/nginx"
        assert first.pulls == 123 and first.stars == 9
        call = mocked.await_args
        assert call.args[1] == "https://docker.1ms.run/v1/search"
        assert call.kwargs["params"] == {"q": "nginx", "n": "3", "page": "2"}

    async def test_proxy_search_uses_configured_http_scheme(self):
        spec = SearchProviderSpec(
            id="proxy-intranet",
            name="内网镜像搜索",
            kind="proxy",
            registry="docker.io",
            api_host="mirror.intranet:5000",
            api_scheme="http",
        )
        mocked = AsyncMock(return_value=json.dumps({"num_results": 0, "results": []}).encode())
        with patch.object(providers, "_get_body", new=mocked):
            result = await providers.search_proxy_dockerhub(object(), spec, "nginx", 1, 10, 3.0)
        assert result.items == []
        assert mocked.await_args.args[1] == "http://mirror.intranet:5000/v1/search"

    async def test_aityp_groups_cached_records_and_filters_unsupported_registry(self):
        payload = {
            "count": 5,
            "error": False,
            "results": [
                {
                    "source": "docker.io/nginx:1.27.0",
                    "mirror": "swr.example/ddn/docker.io/nginx:1.27.0",
                    "platform": "linux/amd64",
                    "size": "187.64MB",
                    "createdAt": "2024-06-14T16:05:53.67+08:00",
                },
                {
                    "source": "docker.io/library/nginx:latest",
                    "mirror": "swr.example/ddn/docker.io/nginx:latest",
                    "platform": "linux/amd64",
                    "size": "187.69MB",
                    "createdAt": "2024-08-25T17:25:00.706+08:00",
                },
                {
                    "source": "ghcr.io/astral-sh/uv:python3.12-bookworm-slim",
                    "mirror": "swr.example/ddn/ghcr.io/astral-sh/uv:python3.12-bookworm-slim",
                    "platform": "linux/amd64",
                    "size": "151.15MB",
                    "createdAt": "2024-09-11T15:40:33.771+08:00",
                },
                {
                    "source": "ghcr.io/astral-sh/uv:0.4.0",
                    "mirror": "swr.example/ddn/ghcr.io/astral-sh/uv:0.4.0",
                    "platform": "linux/amd64",
                    "size": "150MB",
                    "createdAt": "2024-08-11T15:40:33.771+08:00",
                },
                {
                    "source": "registry.k8s.io/nginx-slim:0.21",
                    "mirror": "swr.example/ddn/registry.k8s.io/nginx-slim:0.21",
                    "platform": "linux/amd64",
                    "size": "95.34MB",
                    "createdAt": "2025-07-24T17:07:44.468+08:00",
                },
            ],
        }
        with patch.object(providers, "_get_body", new=AsyncMock(return_value=json.dumps(payload).encode())):
            page1 = await providers.search_aityp(object(), "nginx", 1, 1, 3.0)
            page2 = await providers.search_aityp(object(), "nginx", 2, 1, 3.0)
        assert page1.total == 2
        assert page1.has_more is True
        assert len(page1.items) == 1
        first = page1.items[0]
        assert first.reference == "docker.io/library/nginx"
        assert first.latest_tag == "latest"
        assert "2 个缓存标签" in first.description
        assert "187.69MB" in first.description
        assert first.updated_at == "2024-08-25T17:25:00.706+08:00"
        assert first.source == "aityp"
        assert page2.has_more is False
        assert [item.reference for item in page2.items] == ["ghcr.io/astral-sh/uv"]
        assert page2.items[0].latest_tag == "python3.12-bookworm-slim"

    async def test_custom_registry_catalog_search_and_ranking(self):
        custom = CustomRegistrySpec(
            id="registry-harbor",
            name="Harbor",
            registry="harbor.example.com",
            description="内部",
        )
        spec = SearchProviderSpec(
            id="registry-harbor",
            name="Harbor",
            kind="registry",
            registry="harbor.example.com",
            description="内部",
            builtin=False,
            custom=custom,
        )
        repos = ["team/nginx", "team/nginx-ingress", "other/app", "library/nginx"]
        with patch.object(providers, "_catalog_for", new=AsyncMock(return_value=repos)):
            result = await providers.search_custom_registry(object(), spec, "nginx", 1, 2, 3.0)
        assert result.total == 3
        assert result.has_more is True
        # exact tail matches rank before prefix matches; shorter names first
        assert [item.reference for item in result.items] == [
            "harbor.example.com/library/nginx",
            "harbor.example.com/team/nginx",
        ]
        assert result.items[0].source == "registry-harbor"

    async def test_provider_http_errors(self):
        class FakeResponse:
            def __init__(self, status):
                self.status = status

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def read(self):
                return b""

        class FakeSession:
            def __init__(self, status):
                self.status = status

            def get(self, *args, **kwargs):
                return FakeResponse(self.status)

        with pytest.raises(ProviderError, match="限流"):
            await providers._get_body(FakeSession(429), "https://x", params={}, headers={}, timeout=1, provider_name="X")
        with pytest.raises(ProviderError, match="HTTP 500"):
            await providers._get_body(FakeSession(500), "https://x", params={}, headers={}, timeout=1, provider_name="X")

    async def test_get_body_passes_image_search_tls_verify_setting(self):
        class FakeResponse:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def read(self):
                return b"{}"

        class RecordingSession:
            def __init__(self):
                self.calls = []

            def get(self, *args, **kwargs):
                self.calls.append(kwargs)
                return FakeResponse()

        session = RecordingSession()
        with patch.object(settings, "IMAGE_SEARCH_TLS_VERIFY", False):
            await providers._get_body(
                session, "https://intranet.example", params={}, headers={}, timeout=1, provider_name="X"
            )
        with patch.object(settings, "IMAGE_SEARCH_TLS_VERIFY", True):
            await providers._get_body(
                session, "https://public.example", params={}, headers={}, timeout=1, provider_name="X"
            )
        assert session.calls[0]["ssl"] is False
        assert session.calls[1]["ssl"] is True


# ── Registry v2 HTTP (local aiohttp server) ───────────────────


@pytest.fixture
async def local_registry():
    """A tiny Registry v2 stand-in with Bearer auth, tags, manifests, catalog."""
    state = {"token_calls": 0, "auth_headers": [], "tag_pages": 0}
    app = web.Application()

    async def token(request: web.Request):
        state["token_calls"] += 1
        assert request.query.get("service") == "local-registry"
        if request.query.get("scope") != "registry:catalog:*":
            assert request.query.get("scope") == "repository:team/app:pull"
        return web.json_response({"token": "test-token"})

    async def v2(request: web.Request):
        path = request.match_info.get("tail", "")
        state["auth_headers"].append(request.headers.get("Authorization"))
        if request.headers.get("Authorization") != "Bearer test-token":
            scope = "registry:catalog:*" if path == "_catalog" else "repository:team/app:pull"
            return web.Response(
                status=401,
                headers={
                    "WWW-Authenticate": (
                        f'Bearer realm="http://{request.host}/token",service="local-registry",scope="{scope}"'
                    )
                },
            )
        if path == "team/app/tags/list":
            return web.json_response({"name": "team/app", "tags": ["v2", "latest", "v1.10", "v1.9"]})
        if path == "team/paged/tags/list":
            if request.query.get("last") == "v1":
                return web.json_response({"name": "team/paged", "tags": ["v2", "v3"]})
            return web.json_response(
                {"name": "team/paged", "tags": ["v1"]},
                headers={"Link": '</v2/team/paged/tags/list?last=v1&n=1000>; rel="next"'},
            )
        if path == "team/nolist/tags/list":
            return web.json_response({"name": "disable-list-tags", "tags": []})
        if path == "_catalog":
            if request.query.get("page") == "2":
                return web.json_response({"repositories": ["team/c"]})
            return web.json_response(
                {"repositories": ["team/a", "team/b"]},
                headers={"Link": '</v2/_catalog?n=2&page=2>; rel="next"'},
            )
        if path == "team/app/manifests/latest":
            return web.json_response(
                {
                    "schemaVersion": 2,
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "config": {},
                    "layers": [],
                },
                headers={"Docker-Content-Digest": "sha256:abc"},
            )
        if path == "team/html/manifests/latest":
            return web.Response(
                text="<html><body>blocked by proxy challenge</body></html>",
                content_type="text/html",
                status=200,
            )
        if path == "team/app/manifests/missing":
            return web.json_response({"errors": [{"code": "MANIFEST_UNKNOWN"}]}, status=404)
        if path == "team/nohead/manifests/latest":
            if request.method == "HEAD":
                return web.Response(status=405)
            return web.json_response(
                {
                    "schemaVersion": 2,
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "config": {},
                    "layers": [],
                },
                headers={"Docker-Content-Digest": "sha256:get"},
            )
        return web.json_response({"errors": [{"code": "NAME_UNKNOWN"}]}, status=404)

    app.router.add_get("/token", token)
    app.router.add_route("*", "/v2/{tail:.*}", v2)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    endpoint = RegistryEndpoint(
        id="local",
        name="Local Registry",
        kind="mirror",
        registry=f"127.0.0.1:{port}",
        probe_host=f"127.0.0.1:{port}",
        upstream="dockerhub",
        scheme="http",
        tls_verify=True,
    )
    try:
        yield state, endpoint
    finally:
        await runner.cleanup()


class TestRegistryV2:
    async def test_fetch_tags_handles_bearer_token_flow(self, local_registry):
        state, endpoint = local_registry
        async with aiohttp.ClientSession() as session:
            tags, truncated = await fetch_tags(session, endpoint, "team/app", 3.0)
        assert tags == ["v2", "latest", "v1.10", "v1.9"]
        assert truncated is False
        assert state["token_calls"] == 1

    async def test_fetch_tags_disabled_listing_raises(self, local_registry):
        _, endpoint = local_registry
        async with aiohttp.ClientSession() as session:
            with pytest.raises(RegistryAccessError, match="disable-list-tags"):
                await fetch_tags(session, endpoint, "team/nolist", 3.0)

    async def test_fetch_tags_follows_link_pagination_and_caps(self, local_registry):
        _, endpoint = local_registry
        async with aiohttp.ClientSession() as session:
            tags, truncated = await fetch_tags(session, endpoint, "team/paged", 3.0)
            assert tags == ["v1", "v2", "v3"]
            assert truncated is False

            capped_pages, truncated_pages = await fetch_tags(
                session, endpoint, "team/paged", 3.0, max_pages=1
            )
            assert capped_pages == ["v1"]
            assert truncated_pages is True

            capped_tags, truncated_tags = await fetch_tags(
                session, endpoint, "team/paged", 3.0, max_tags=2
            )
            assert capped_tags == ["v1", "v2"]
            assert truncated_tags is True

    async def test_check_manifest_available_missing_and_get_fallback(self, local_registry):
        _, endpoint = local_registry
        async with aiohttp.ClientSession() as session:
            ok = await check_manifest(session, endpoint, "team/app", "latest", 3.0)
            missing = await check_manifest(session, endpoint, "team/app", "missing", 3.0)
            html = await check_manifest(session, endpoint, "team/html", "latest", 3.0)
            fallback = await check_manifest(session, endpoint, "team/nohead", "latest", 3.0)
        assert ok == ManifestCheck(available=True, status="available", digest="sha256:abc")
        assert missing.available is False and missing.status == "unavailable"
        assert "不存在" in (missing.error or "")
        assert html.available is None and html.status == "error"
        assert "无效" in (html.error or "")
        assert fallback.available is True and fallback.digest == "sha256:get"

    async def test_check_manifest_timeout_is_unknown_not_unavailable(self):
        endpoint = RegistryEndpoint(
            id="slow",
            name="Slow",
            kind="mirror",
            registry="127.0.0.1:1",
            probe_host="127.0.0.1:1",
            upstream="dockerhub",
            scheme="http",
        )
        async with aiohttp.ClientSession() as session:
            outcome = await check_manifest(session, endpoint, "team/app", "latest", 0.05)
        assert outcome.available is None
        assert outcome.status == "error"

    async def test_catalog_paginates_same_origin_link(self, local_registry):
        _, endpoint = local_registry
        async with aiohttp.ClientSession() as session:
            repos = await fetch_catalog(session, endpoint, 3.0, page_size=2)
        assert repos == ["team/a", "team/b", "team/c"]

    async def test_external_link_header_is_not_followed(self):
        endpoint = RegistryEndpoint(
            id="x", name="X", kind="upstream", registry="x", probe_host="x", upstream="dockerhub"
        )
        result = registry.HttpResult(
            status=200,
            headers={"Link": '<https://evil.example/v2/_catalog?page=2>; rel="next"'},
            body=b'{"repositories": ["a/b"]}',
        )
        from unittest.mock import patch as sync_patch

        with sync_patch("app.features.images.registry._request_with_auth", new=AsyncMock(return_value=result)):
            repos = await fetch_catalog(object(), endpoint, 3.0, page_size=1)
        assert repos == ["a/b"]

    def test_authfile_credentials_become_basic_header(self, tmp_path):
        auth = base64.b64encode(b"alice:s3cret").decode()
        authfile = tmp_path / "auth.json"
        authfile.write_text(json.dumps({"auths": {"registry.example.com": {"auth": auth}}}), encoding="utf-8")
        with patch.object(settings, "REGISTRY_AUTH_FILE", str(authfile)):
            header, account = registry._basic_auth("registry.example.com")
        assert header == f"Basic {auth}"
        assert account == "alice"


# ── Service behavior ──────────────────────────────────────────


def _item(source: str, name: str) -> ImageSearchItem:
    return ImageSearchItem(
        source=source,
        source_name=source.upper(),
        registry="docker.io",
        repository=f"library/{name}",
        reference=f"docker.io/library/{name}",
        name=name,
    )


class TestSearchService:
    async def test_results_interleave_and_isolate_source_errors(self):
        async def fake_search(session, spec, query, page, page_size, timeout):
            if spec.id == "quay":
                raise ProviderError("Quay 暂时不可用")
            if spec.id == "dockerhub":
                return providers.ProviderSearchResult(items=[_item("dockerhub", "a"), _item("dockerhub", "b")], total=20, has_more=True)
            return providers.ProviderSearchResult(items=[_item("ghcr", "c")], total=1, has_more=False)

        async def excluded_search(*args, **kwargs):
            raise AssertionError("unselected provider must not be called")

        with patch.object(service, "search_with_provider", side_effect=fake_search):
            response = await service.search_images("abc", page_size=2)
        assert [item.reference for item in response.results] == [
            "docker.io/library/a",
            "docker.io/library/c",
            "docker.io/library/b",
        ]
        statuses = {status.id: status for status in response.sources}
        assert statuses["dockerhub"].status == "ok"
        assert statuses["dockerhub"].has_more is True
        assert statuses["quay"].status == "error"
        assert "Quay" in (statuses["quay"].error or "")
        assert statuses["ghcr"].status == "ok"
        assert response.has_more is True

        with patch.object(service, "search_with_provider", side_effect=fake_search) as mock:
            actual = await service.search_images("abc", source="ghcr")
        assert len(actual.sources) == 1
        assert actual.sources[0].id == "ghcr"
        assert len(mock.await_args_list) == 1

    async def test_results_dedupe_same_repository_across_sources(self):
        async def fake_search(session, spec, query, page, page_size, timeout):
            if spec.id == "dockerhub":
                return providers.ProviderSearchResult(
                    items=[_item("dockerhub", "a"), _item("dockerhub", "b")], total=2
                )
            if spec.id == "proxy-docker-1ms":
                return providers.ProviderSearchResult(
                    items=[_item("proxy-docker-1ms", "a"), _item("proxy-docker-1ms", "c")],
                    total=2,
                )
            return providers.ProviderSearchResult()

        with patch.object(service, "search_with_provider", side_effect=fake_search):
            response = await service.search_images("abc")
        assert [item.reference for item in response.results] == [
            "docker.io/library/a",
            "docker.io/library/b",
            "docker.io/library/c",
        ]
        # The first provider in order owns the surviving representative.
        assert response.results[0].source == "dockerhub"
        assert response.results[2].source == "proxy-docker-1ms"

    async def test_results_can_keep_each_source_bucket_for_client_side_tabs(self):
        async def fake_search(session, spec, query, page, page_size, timeout):
            if spec.id == "dockerhub":
                return providers.ProviderSearchResult(
                    items=[_item("dockerhub", "a"), _item("dockerhub", "b")], total=2
                )
            if spec.id == "proxy-docker-1ms":
                return providers.ProviderSearchResult(
                    items=[_item("proxy-docker-1ms", "a"), _item("proxy-docker-1ms", "c")],
                    total=2,
                )
            return providers.ProviderSearchResult()

        with patch.object(service, "search_with_provider", side_effect=fake_search):
            response = await service.search_images("abc", dedupe=False)
        assert [(item.source, item.reference) for item in response.results] == [
            ("dockerhub", "docker.io/library/a"),
            ("proxy-docker-1ms", "docker.io/library/a"),
            ("dockerhub", "docker.io/library/b"),
            ("proxy-docker-1ms", "docker.io/library/c"),
        ]

    async def test_unknown_source_and_invalid_paging_raise_domain_errors(self):
        with pytest.raises(MirrorXError) as exc:
            await service.search_images("nginx", source="does-not-exist")
        assert exc.value.code == "INVALID_IMAGE_SEARCH_SOURCE"
        with pytest.raises(MirrorXError) as exc:
            await service.search_images("nginx", page=0)
        assert exc.value.code == "INVALID_SEARCH_PAGE"
        with pytest.raises(MirrorXError) as exc:
            await service.search_images("nginx", page_size=51)
        assert exc.value.code == "INVALID_SEARCH_PAGE_SIZE"

    async def test_no_search_sources_configured_raises_domain_error(self):
        with patch.object(settings, "IMAGE_SEARCH_PUBLIC_SOURCES", False), \
             patch.object(settings, "IMAGE_SEARCH_MIRRORS", "none"), \
             patch.object(settings, "IMAGE_SEARCH_REGISTRIES", ""):
            with pytest.raises(MirrorXError) as exc:
                await service.search_images("nginx")
        assert exc.value.code == "IMAGE_SEARCH_NO_SOURCES"
        assert exc.value.status_code == 503

    async def test_tags_fallback_and_latest_first(self):
        fallback_location = RegistryEndpoint(
            id="docker-1ms", name="1ms", kind="mirror", registry="docker.1ms.run", probe_host="docker.1ms.run", upstream="dockerhub"
        )
        direct = RegistryEndpoint(
            id="docker.io", name="Docker Hub", kind="upstream", registry="docker.io", probe_host="registry-1.docker.io", upstream="dockerhub"
        )
        calls = []

        async def fake_fetch(session, location, path, timeout):
            calls.append(location.id)
            if location.id == "docker.io":
                raise RegistryAccessError("超时")
            return ["1.9", "latest", "1.10", "1.9"], False

        with patch.object(service, "build_locations", return_value=[direct, fallback_location]), \
             patch.object(service, "fetch_tags", side_effect=fake_fetch), \
             patch.object(service, "fetch_dockerhub_tags", side_effect=ProviderError("hub down")):
            response = await service.list_image_tags("nginx")
        assert calls == ["docker.io", "docker-1ms"]
        assert response.source.id == "docker-1ms"
        assert response.tags == ["latest", "1.10", "1.9"]

    async def test_tags_prefers_dockerhub_api_for_direct(self):
        direct = RegistryEndpoint(
            id="docker.io", name="Docker Hub", kind="upstream", registry="docker.io", probe_host="registry-1.docker.io", upstream="dockerhub"
        )
        with patch.object(service, "build_locations", return_value=[direct]), \
             patch.object(service, "fetch_dockerhub_tags", new=AsyncMock(return_value=(["1.0", "latest"], True))):
            response = await service.list_image_tags("nginx")
        assert response.source.id == "docker.io"
        assert response.tags == ["latest", "1.0"]
        assert response.truncated is True

    async def test_all_tag_sources_failing_returns_502_details(self):
        direct = RegistryEndpoint(
            id="docker.io", name="Docker Hub", kind="upstream", registry="docker.io", probe_host="registry-1.docker.io", upstream="dockerhub"
        )
        with patch.object(service, "build_locations", return_value=[direct]), \
             patch.object(service, "fetch_dockerhub_tags", side_effect=ProviderError("hub down")), \
             patch.object(service, "fetch_tags", side_effect=RegistryAccessError("timeout")):
            with pytest.raises(MirrorXError) as exc:
                await service.list_image_tags("nginx")
        assert exc.value.status_code == 502
        assert exc.value.code == "IMAGE_TAGS_UNAVAILABLE"
        assert exc.value.details["attempts"][0]["id"] == "docker.io"

    async def test_availability_probes_all_candidates_in_order(self):
        direct = build_locations(resolve_reference("nginx"))[0]
        mirror = RegistryEndpoint(
            id="docker-1ms", name="1ms", kind="mirror", registry="docker.1ms.run", probe_host="docker.1ms.run", upstream="dockerhub"
        )

        async def fake_manifest(session, location, path, tag, timeout):
            assert path == "library/nginx"
            assert tag == "latest"
            if location.id == "docker.io":
                return ManifestCheck(available=None, status="error", error="请求超时")
            return ManifestCheck(available=True, status="available", digest="sha256:ok")

        with patch.object(service, "build_locations", return_value=[direct, mirror]), \
             patch.object(service, "check_manifest", side_effect=fake_manifest):
            response = await service.check_image_availability("nginx")
        assert response.reference == "docker.io/library/nginx"
        assert response.tag == "latest"
        assert [result.id for result in response.results] == ["docker.io", "docker-1ms"]
        assert response.results[0].available is None and response.results[0].status == "error"
        assert response.results[1].available is True
        assert response.results[1].image == "docker.1ms.run/library/nginx:latest"


# ── API contract ──────────────────────────────────────────────


class TestImageSearchAPI:
    def test_sources_lists_builtin_providers_and_mirrors(self, client):
        resp = client.get("/api/images/sources")
        assert resp.status_code == 200
        data = resp.json()
        assert data["enabled"] is True
        ids = [source["id"] for source in data["sources"]]
        assert ids[:3] == ["dockerhub", "quay", "ghcr"]
        assert "proxy-docker-1ms" in ids
        assert "proxy-docker-xuanyuan" in ids
        assert "aityp" in ids
        assert any(mirror["id"] == "docker-1ms" for mirror in data["mirrors"])
        assert all(mirror["id"] != "docker-xuanyuan" for mirror in data["mirrors"])

    def test_sources_reflects_disabled_feature(self, client):
        with patch.object(settings, "IMAGE_SEARCH_ENABLED", False):
            resp = client.get("/api/images/sources")
            assert resp.status_code == 200
            assert resp.json()["enabled"] is False
            search = client.get("/api/images/search", params={"q": "nginx"})
            assert search.status_code == 503
            assert search.json()["error"]["code"] == "IMAGE_SEARCH_DISABLED"

    def test_sources_support_intranet_only_configuration(self, client):
        custom = json.dumps(
            [{"id": "harbor", "name": "内网 Harbor", "registry": "harbor.intranet", "scheme": "http"}]
        )
        with patch.object(settings, "IMAGE_SEARCH_PUBLIC_SOURCES", False), \
             patch.object(settings, "IMAGE_SEARCH_MIRRORS", "none"), \
             patch.object(settings, "IMAGE_SEARCH_REGISTRIES", custom):
            resp = client.get("/api/images/sources")
        assert resp.status_code == 200
        data = resp.json()
        assert data["enabled"] is True
        assert [source["id"] for source in data["sources"]] == ["registry-harbor"]
        assert data["mirrors"] == []

    def test_search_endpoint_filters_sources_and_validates(self, client):
        fake = AsyncMock(
            return_value=providers.ProviderSearchResult(items=[_item("ghcr", "nginx")], total=1, has_more=False)
        )
        with patch.object(service, "search_with_provider", fake):
            resp = client.get("/api/images/search", params={"q": "nginx", "source": "ghcr"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["query"] == "nginx"
            assert [item["reference"] for item in data["results"]] == ["docker.io/library/nginx"]
            assert data["sources"][0]["id"] == "ghcr"

            bad = client.get("/api/images/search", params={"q": "nginx", "source": "bogus"})
            assert bad.status_code == 400
            assert bad.json()["error"]["code"] == "INVALID_IMAGE_SEARCH_SOURCE"

            missing = client.get("/api/images/search")
            assert missing.status_code == 422

    def test_search_endpoint_supports_opt_out_of_cross_source_dedupe(self, client):
        async def fake_search(session, spec, query, page, page_size, timeout):
            if spec.id == "dockerhub":
                return providers.ProviderSearchResult(items=[_item("dockerhub", "nginx")], total=1)
            if spec.id == "proxy-docker-1ms":
                return providers.ProviderSearchResult(items=[_item("proxy-docker-1ms", "nginx")], total=1)
            return providers.ProviderSearchResult()

        with patch.object(service, "search_with_provider", side_effect=fake_search):
            raw = client.get(
                "/api/images/search",
                params={"q": "nginx", "source": "dockerhub,proxy-docker-1ms", "dedupe": "false"},
            )
            deduped = client.get(
                "/api/images/search",
                params={"q": "nginx", "source": "dockerhub,proxy-docker-1ms"},
            )
        assert raw.status_code == 200
        assert [(item["source"], item["reference"]) for item in raw.json()["results"]] == [
            ("dockerhub", "docker.io/library/nginx"),
            ("proxy-docker-1ms", "docker.io/library/nginx"),
        ]
        assert deduped.status_code == 200
        assert [item["source"] for item in deduped.json()["results"]] == ["dockerhub"]

    def test_tags_endpoint_returns_sorted_tags(self, client):
        with patch.object(service, "fetch_dockerhub_tags", new=AsyncMock(return_value=(["1.9", "latest", "1.10"], False))):
            resp = client.get("/api/images/tags", params={"reference": "docker.io/library/nginx:latest"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["reference"] == "docker.io/library/nginx"
        assert data["source"]["id"] == "docker.io"
        assert data["source"]["image"] == "docker.io/library/nginx"
        assert data["tags"] == ["latest", "1.10", "1.9"]
        assert data["truncated"] is False

    def test_availability_endpoint_returns_all_sources(self, client):
        names = [mirror.id for mirror in get_mirrors() if mirror.upstream == "dockerhub"]
        fake = AsyncMock(return_value=ManifestCheck(available=True, status="available", digest="sha256:ok"))
        with patch.object(service, "check_manifest", fake), \
             patch.object(settings, "IMAGE_SEARCH_TIMEOUT", 2.0):
            resp = client.get("/api/images/availability", params={"reference": "nginx", "tag": "latest"})
        assert resp.status_code == 200
        data = resp.json()
        ids = [item["id"] for item in data["results"]]
        assert ids == ["docker.io", *names]
        assert all(item["available"] is True for item in data["results"])
        by_id = {item["id"]: item for item in data["results"]}
        assert by_id["docker.io"]["auto_select"] is True
        assert by_id["docker-1ms"]["auto_select"] is True
        assert by_id["gh-proxy"]["auto_select"] is False
        assert by_id["gh-proxy-v4"]["auto_select"] is False
        direct_call = fake.await_args_list[0].args
        assert direct_call[1].probe_host == "registry-1.docker.io"
        assert direct_call[2] == "library/nginx"
        assert direct_call[3] == "latest"

    def test_availability_rejects_unconfigured_and_bad_tag(self, client):
        bad_host = client.get("/api/images/availability", params={"reference": "evil.example.com/team/app"})
        assert bad_host.status_code == 400
        assert bad_host.json()["error"]["code"] == "UNSUPPORTED_IMAGE_REGISTRY"
        bad_tag = client.get("/api/images/availability", params={"reference": "nginx", "tag": "not a tag"})
        assert bad_tag.status_code == 400
        assert bad_tag.json()["error"]["code"] == "INVALID_IMAGE_TAG"

    def test_openapi_registers_image_search_routes(self, client):
        resp = client.get("/openapi.json")
        assert resp.status_code == 200
        spec = resp.json()
        for path in ("/api/images/sources", "/api/images/search", "/api/images/tags", "/api/images/availability"):
            assert path in spec["paths"]
        assert "image-search" in {tag["name"] for tag in spec["tags"]}
        links = client.get("/api").json()["links"]
        assert links["image_search"] == "/api/images/search"
        assert links["image_sources"] == "/api/images/sources"
