"""Tests for the public model discovery boards (Hugging Face + ModelScope).

No test touches the network: ``_get_json`` / ``_put_json`` are replaced with
in-memory fakes that record every request so board sizes, fallback order,
secondary-ranking supplements and de-duplication can be asserted.
"""
from __future__ import annotations

import pytest

from app.features.models import service as model_service
from app.features.models.discovery import (
    DiscoveryError,
    DiscoveryHTTPError,
    DiscoveryService,
)


class _Settings:
    hf_endpoint = "https://hf.test"
    hf_fallback_endpoints: list[str] = []
    modelscope_endpoint = "https://ms.test"
    discovery_timeout = 2
    discovery_cache_ttl = 300


def _service() -> DiscoveryService:
    return DiscoveryService(_Settings())


# ── Hugging Face fakes ─────────────────────────────────────────────


def _hf_model(i: int, **extra) -> dict:
    return {
        "id": f"org/model-{i}",
        "likes": 100 + i,
        "downloads": 1000 + i,
        "trendingScore": 500 - i,
        "pipeline_tag": "text-generation",
        "lastModified": "2026-01-01T00:00:00.000Z",
        **extra,
    }


def _hf_trending_payload(items: list[dict]) -> dict:
    return {"recentlyTrending": [{"repoType": "model", "repoData": item} for item in items]}


class FakeHF:
    def __init__(self, *, trending=None, models=None, trending_error=None, models_error=None):
        self.trending = _hf_trending_payload([]) if trending is None else trending
        self.models = [] if models is None else models
        self.trending_error = trending_error
        self.models_error = models_error
        self.calls: list[tuple[str, dict]] = []

    def get_json(self, url: str, params: dict | None = None):
        self.calls.append((url, dict(params or {})))
        if url == "https://hf.test/api/trending":
            if self.trending_error is not None:
                raise self.trending_error
            return self.trending
        if url == "https://hf.test/api/models":
            if self.models_error is not None:
                raise self.models_error
            return self.models
        raise AssertionError(f"unexpected Hugging Face URL: {url}")


def _hf_service(fake: FakeHF) -> DiscoveryService:
    svc = _service()
    svc._get_json = fake.get_json
    return svc


def test_hf_default_limit_10_uses_official_trending_only():
    fake = FakeHF(trending=_hf_trending_payload([_hf_model(i) for i in range(10)]))
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface")

    assert [item["id"] for item in result["items"]] == [f"org/model-{i}" for i in range(10)]
    assert fake.calls == [("https://hf.test/api/trending", {"type": "model", "limit": 10})]
    assert result["limit"] == 10 and result["provider"] == "huggingface"
    assert result["official_limit"] == 10 and result["supplemented"] is False
    assert result["source"]["official_limit"] == 10
    assert result["source"]["supplemented"] is False
    assert result["source"]["endpoint"] == "https://hf.test"
    assert result["cached"] is False and result["stale"] is False
    assert "notice" not in result


def test_hf_small_limit_is_capped_without_calling_the_supplement_endpoint():
    fake = FakeHF(trending=_hf_trending_payload([_hf_model(i) for i in range(10)]))
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface", limit=5)

    assert [item["id"] for item in result["items"]] == [f"org/model-{i}" for i in range(5)]
    assert fake.calls == [("https://hf.test/api/trending", {"type": "model", "limit": 5})]
    assert result["supplemented"] is False and "notice" not in result


def test_hf_small_limit_400_still_falls_back_to_trending_score():
    fake = FakeHF(
        trending_error=DiscoveryHTTPError("HTTP 400: bad limit", 400),
        models=[_hf_model(i) for i in range(12)],
    )
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface", limit=10)

    assert [item["id"] for item in result["items"]] == [f"org/model-{i}" for i in range(10)]
    assert fake.calls == [
        ("https://hf.test/api/trending", {"type": "model", "limit": 10}),
        ("https://hf.test/api/models", {"sort": "trendingScore", "direction": -1, "limit": 10}),
    ]
    assert result["supplemented"] is False and "notice" not in result


def test_hf_limit_20_supplements_with_trending_score_and_dedupes():
    official = [_hf_model(i) for i in range(10)]
    supplement = [_hf_model(i) for i in range(5, 26)]  # overlaps official 5..9
    supplement.insert(2, _hf_model(7))  # duplicate inside the supplement payload
    supplement.insert(0, _hf_model(99, private=True))  # private entries are never returned
    fake = FakeHF(trending=_hf_trending_payload(official), models=supplement)
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface", limit=20)

    ids = [item["id"] for item in result["items"]]
    assert ids == [f"org/model-{i}" for i in range(20)]
    assert len(set(ids)) == 20
    assert fake.calls[0] == ("https://hf.test/api/trending", {"type": "model", "limit": 10})
    assert fake.calls[1] == ("https://hf.test/api/models", {"sort": "trendingScore", "direction": -1, "limit": 20})
    assert result["supplemented"] is True and result["official_limit"] == 10
    assert result["source"]["supplemented"] is True
    assert result["source"]["supplement_sort"] == "trendingScore"
    assert "10" in result["notice"] and "trendingScore" in result["notice"]


@pytest.mark.parametrize("status", [400, 500])
def test_hf_limit_30_falls_back_to_models_when_trending_fails(status):
    # A high-limit /api/trending call may return 400, and any trending failure
    # above 10 must still fall back so larger boards stay available.
    models = [_hf_model(i) for i in range(35)] + [_hf_model(0), _hf_model(3, private=True)]
    fake = FakeHF(
        trending_error=DiscoveryHTTPError(f"HTTP {status}: unavailable", status),
        models=models,
    )
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface", limit=30)

    ids = [item["id"] for item in result["items"]]
    assert ids == [f"org/model-{i}" for i in range(30)]
    assert len(set(ids)) == 30
    assert fake.calls == [
        ("https://hf.test/api/trending", {"type": "model", "limit": 10}),
        ("https://hf.test/api/models", {"sort": "trendingScore", "direction": -1, "limit": 30}),
    ]
    assert result["supplemented"] is True and result["official_limit"] == 10
    assert "trendingScore" in result["notice"]


def test_hf_short_official_payload_is_filled_for_small_limit():
    official = [_hf_model(i) for i in range(3)]
    models = [_hf_model(i) for i in range(8)]  # overlaps official 0..2, adds 3..7
    fake = FakeHF(trending=_hf_trending_payload(official), models=models)
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface", limit=5)

    assert [item["id"] for item in result["items"]] == [f"org/model-{i}" for i in range(5)]
    assert fake.calls[1] == ("https://hf.test/api/models", {"sort": "trendingScore", "direction": -1, "limit": 5})
    assert result["supplemented"] is False and "notice" not in result


def test_hf_supplement_failure_keeps_the_official_top10():
    fake = FakeHF(
        trending=_hf_trending_payload([_hf_model(i) for i in range(10)]),
        models_error=DiscoveryHTTPError("HTTP 500: boom", 500),
    )
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface", limit=20)

    assert [item["id"] for item in result["items"]] == [f"org/model-{i}" for i in range(10)]
    assert result["supplemented"] is False
    assert "10" in result["notice"] and "20" in result["notice"]


def test_hf_all_failures_surface_as_discovery_error():
    fake = FakeHF(
        trending_error=DiscoveryHTTPError("HTTP 500: down", 500),
        models_error=DiscoveryHTTPError("HTTP 500: down", 500),
    )
    svc = _hf_service(fake)

    with pytest.raises(DiscoveryError):
        svc.leaderboard("huggingface", limit=20)


def test_hf_limit_is_clamped_to_30_at_the_service():
    fake = FakeHF(
        trending=_hf_trending_payload([_hf_model(i) for i in range(10)]),
        models=[_hf_model(i) for i in range(60)],
    )
    svc = _hf_service(fake)

    result = svc.leaderboard("huggingface", limit=99)

    assert result["limit"] == 30 and len(result["items"]) == 30
    assert fake.calls[1] == ("https://hf.test/api/models", {"sort": "trendingScore", "direction": -1, "limit": 30})


# ── ModelScope fakes ───────────────────────────────────────────────


def _ms_card(i: int, *, prefix: str = "official", **extra) -> dict:
    return {
        "Path": "msorg",
        "Name": f"{prefix}-{i}",
        "Downloads": 5000 + i,
        "Tasks": [{"Name": "text-generation"}],
        "LastUpdatedTime": "2026-01-01T00:00:00Z",
        **extra,
    }


def _ms_trending_payload(items: list[dict]) -> dict:
    return {"Success": True, "Code": 200, "Data": {"Trends": [{"Card": item} for item in items]}}


def _ms_models_payload(items: list[dict]) -> dict:
    return {"Success": True, "Code": 200, "Data": {"Model": {"Models": items}}}


class FakeMS:
    def __init__(self, *, trend=None, models=None, trend_error=None, models_error=None):
        self.trend = _ms_trending_payload([]) if trend is None else trend
        self.models = [] if models is None else models
        self.trend_error = trend_error
        self.models_error = models_error
        self.get_calls: list[tuple[str, dict]] = []
        self.put_calls: list[tuple[str, dict]] = []

    def get_json(self, url: str, params: dict | None = None):
        self.get_calls.append((url, dict(params or {})))
        if self.trend_error is not None:
            raise self.trend_error
        return self.trend

    def put_json(self, url: str, payload: dict | None = None):
        self.put_calls.append((url, dict(payload or {})))
        if self.models_error is not None:
            raise self.models_error
        return self.models if isinstance(self.models, dict) else _ms_models_payload(self.models)


def _ms_service(fake: FakeMS) -> DiscoveryService:
    svc = _service()
    svc._get_json = fake.get_json
    svc._put_json = fake.put_json
    return svc


def test_modelscope_limit_10_uses_only_the_official_trend():
    fake = FakeMS(trend=_ms_trending_payload([_ms_card(i) for i in range(10)]))
    svc = _ms_service(fake)

    result = svc.leaderboard("modelscope", limit=10)

    assert [item["id"] for item in result["items"]] == [f"msorg/official-{i}" for i in range(10)]
    assert fake.get_calls == [("https://ms.test/api/v1/trend", {"Type": "model"})]
    assert fake.put_calls == []
    assert result["supplemented"] is False and result["official_limit"] == 10
    assert result["source"]["supplemented"] is False
    assert result["source"]["official_limit"] == 10
    assert result["source"]["official_count"] == 10
    assert "notice" not in result


@pytest.mark.parametrize("limit", [20, 30])
def test_modelscope_large_limit_supplements_by_recent_stars_without_duplicates(limit):
    official = [_ms_card(i) for i in range(10)]
    hot = [_ms_card(i, prefix="hot") for i in range(limit + 5)]
    # The downloads-ranked list repeats official and hot entries.
    supplement = [hot[0], official[0], hot[1], hot[1], official[5], *hot[2:]]
    fake = FakeMS(trend=_ms_trending_payload(official), models=supplement)
    svc = _ms_service(fake)

    result = svc.leaderboard("modelscope", limit=limit)

    ids = [item["id"] for item in result["items"]]
    expected = [f"msorg/official-{i}" for i in range(10)] + [
        f"msorg/hot-{i}" for i in range(limit - 10)
    ]
    assert ids == expected
    assert len(ids) == len(set(ids)) == limit
    assert len(fake.put_calls) == 1
    url, payload = fake.put_calls[0]
    assert url == "https://ms.test/api/v1/dolphin/models"
    assert payload["SortBy"] == "StarsCount"
    assert payload["PageSize"] == max(limit * 2, 50)
    assert payload["PageNumber"] == 1
    assert payload["Name"] == ""
    assert result["limit"] == limit and result["provider"] == "modelscope"
    assert result["supplemented"] is True and result["official_limit"] == 10
    assert result["source"]["supplemented"] is True
    assert result["source"]["official_count"] == 10
    assert result["source"]["supplement_sort"] == "stars"
    assert "Top 10" in result["notice"] and "收藏热度" in result["notice"]
    assert "errors" not in result


def test_modelscope_supplement_failure_keeps_the_official_top10():
    fake = FakeMS(
        trend=_ms_trending_payload([_ms_card(i) for i in range(10)]),
        models_error=DiscoveryHTTPError("HTTP 500: dolphin down", 500),
    )
    svc = _ms_service(fake)

    result = svc.leaderboard("modelscope", limit=20)

    assert [item["id"] for item in result["items"]] == [f"msorg/official-{i}" for i in range(10)]
    assert result["supplemented"] is False
    assert len(result["errors"]) == 1
    assert result["errors"][0]["provider"] == "modelscope"
    assert "ModelScope" in result["errors"][0]["message"]
    assert "Top 10" in result["notice"] and "收藏热度" in result["notice"]
    assert len(fake.put_calls) == 1


def test_modelscope_supplement_with_only_duplicates_reports_a_partial_board():
    official = [_ms_card(i) for i in range(10)]
    fake = FakeMS(trend=_ms_trending_payload(official), models=list(official))
    svc = _ms_service(fake)

    result = svc.leaderboard("modelscope", limit=20)

    assert len(result["items"]) == 10
    assert result["supplemented"] is False
    assert "errors" not in result
    assert "10/20" in result["notice"] and "Top 10" in result["notice"]


def test_modelscope_cache_key_includes_limit_and_refresh_bypasses_cache():
    fake = FakeMS(
        trend=_ms_trending_payload([_ms_card(i) for i in range(10)]),
        models=[_ms_card(i, prefix="hot") for i in range(40)],
    )
    svc = _ms_service(fake)

    first10 = svc.leaderboard("modelscope", limit=10)
    assert first10["cached"] is False and len(first10["items"]) == 10
    assert len(fake.get_calls) == 1 and len(fake.put_calls) == 0

    again10 = svc.leaderboard("modelscope", limit=10)
    assert again10["cached"] is True and again10["stale"] is False
    assert len(fake.get_calls) == 1 and len(fake.put_calls) == 0

    first20 = svc.leaderboard("modelscope", limit=20)
    assert first20["cached"] is False and len(first20["items"]) == 20
    assert len(fake.get_calls) == 2 and len(fake.put_calls) == 1
    assert "notice" in first20

    cached20 = svc.leaderboard("modelscope", limit=20)
    assert cached20["cached"] is True and len(cached20["items"]) == 20
    # The informational notice is regenerated for cache hits as well.
    assert "Top 10" in cached20["notice"]
    assert len(fake.get_calls) == 2 and len(fake.put_calls) == 1

    refreshed = svc.leaderboard("modelscope", limit=20, refresh=True)
    assert refreshed["cached"] is False and len(refreshed["items"]) == 20
    assert "Top 10" in refreshed["notice"]
    assert len(fake.get_calls) == 3 and len(fake.put_calls) == 2


def test_modelscope_refresh_failure_returns_stale_cache_with_both_notices():
    fake = FakeMS(
        trend=_ms_trending_payload([_ms_card(i) for i in range(10)]),
        models=[_ms_card(i, prefix="hot") for i in range(40)],
    )
    svc = _ms_service(fake)
    fresh = svc.leaderboard("modelscope", limit=20)
    assert fresh["stale"] is False and "Top 10" in fresh["notice"]

    failing = FakeMS(
        trend_error=DiscoveryHTTPError("HTTP 503: unavailable", 503),
        models_error=DiscoveryHTTPError("HTTP 503: unavailable", 503),
    )
    svc._get_json = failing.get_json
    svc._put_json = failing.put_json

    stale = svc.leaderboard("modelscope", limit=20, refresh=True)

    assert stale["cached"] is True and stale["stale"] is True
    assert len(stale["items"]) == 20
    assert "当前展示最近一次缓存" in stale["notice"]
    assert "Top 10" in stale["notice"]


def test_hf_cache_key_includes_limit_and_notice_survives_cache_hit():
    fake = FakeHF(
        trending=_hf_trending_payload([_hf_model(i) for i in range(10)]),
        models=[_hf_model(i) for i in range(45)],
    )
    svc = _hf_service(fake)

    assert len(svc.leaderboard("huggingface", limit=10)["items"]) == 10
    twenty = svc.leaderboard("huggingface", limit=20)
    assert twenty["cached"] is False and len(twenty["items"]) == 20
    again = svc.leaderboard("huggingface", limit=20)
    assert again["cached"] is True and len(again["items"]) == 20
    assert "trendingScore" in again["notice"]
    assert [params["limit"] for url, params in fake.calls if url.endswith("/api/models")] == [20]


# ── Controller schema ─────────────────────────────────────────────


def test_leaderboard_api_allows_30_defaults_to_10_and_rejects_more(client, monkeypatch):
    captured: dict = {}

    def fake_leaderboard(**kwargs):
        captured.clear()
        captured.update(kwargs)
        return {"provider": kwargs["provider"], "items": [], "limit": kwargs["limit"]}

    monkeypatch.setattr(model_service._discovery, "leaderboard", fake_leaderboard)

    ok = client.get("/api/models/discovery/leaderboard", params={"provider": "huggingface", "limit": 30})
    assert ok.status_code == 200
    assert captured == {"provider": "huggingface", "limit": 30, "refresh": False}

    default = client.get("/api/models/discovery/leaderboard", params={"provider": "modelscope"})
    assert default.status_code == 200
    assert captured == {"provider": "modelscope", "limit": 10, "refresh": False}

    refreshed = client.get(
        "/api/models/discovery/leaderboard",
        params={"provider": "modelscope", "limit": 20, "refresh": "true"},
    )
    assert refreshed.status_code == 200
    assert captured == {"provider": "modelscope", "limit": 20, "refresh": True}

    for bad_limit in (0, 31):
        bad = client.get(
            "/api/models/discovery/leaderboard",
            params={"provider": "huggingface", "limit": bad_limit},
        )
        assert bad.status_code == 422


# ── separate discovery endpoints / auth hints (issue #11) ───────────


class _SplitSettings:
    hf_endpoint = "https://hf-download.test"
    hf_fallback_endpoints = ["https://hf-fallback.test"]
    hf_discovery_endpoints = ["https://hf-discovery.test"]
    modelscope_endpoint = "https://ms-download.test"
    modelscope_discovery_endpoint = "https://ms-discovery.test"
    discovery_timeout = 2
    discovery_cache_ttl = 300


def test_discovery_service_uses_separate_discovery_endpoints():
    svc = DiscoveryService(_SplitSettings())
    assert svc.hf_endpoints == ["https://hf-discovery.test"]
    assert svc.modelscope_endpoint == "https://ms-discovery.test"


def test_model_settings_supports_discovery_endpoint_overrides_and_fallback(monkeypatch):
    from app.features.models import settings_adapter as adapter

    app_settings = adapter.app_settings
    monkeypatch.setattr(app_settings, "MODEL_HF_ENDPOINT", "https://hf-download.test")
    monkeypatch.setattr(app_settings, "MODEL_HF_FALLBACK_ENDPOINTS", "https://hf-fallback.test")
    monkeypatch.setattr(app_settings, "MODEL_MODELSCOPE_ENDPOINT", "https://ms-download.test")
    monkeypatch.delenv("MODEL_HF_DISCOVERY_ENDPOINT", raising=False)
    monkeypatch.delenv("MODEL_MODELSCOPE_DISCOVERY_ENDPOINT", raising=False)
    monkeypatch.setattr(app_settings, "MODEL_HF_DISCOVERY_ENDPOINT", "")
    monkeypatch.setattr(app_settings, "MODEL_MODELSCOPE_DISCOVERY_ENDPOINT", "")
    assert adapter.model_settings.hf_discovery_endpoints == [
        "https://hf-download.test",
        "https://hf-fallback.test",
    ]
    assert adapter.model_settings.modelscope_discovery_endpoint == "https://ms-download.test"
    monkeypatch.setattr(app_settings, "MODEL_HF_DISCOVERY_ENDPOINT", "https://hf-discovery.test, https://hf-discovery2.test")
    monkeypatch.setattr(app_settings, "MODEL_MODELSCOPE_DISCOVERY_ENDPOINT", "https://ms-discovery.test")
    assert adapter.model_settings.hf_discovery_endpoints == [
        "https://hf-discovery.test",
        "https://hf-discovery2.test",
    ]
    assert adapter.model_settings.modelscope_discovery_endpoint == "https://ms-discovery.test"


def test_modelscope_401_suggests_discovery_endpoint_instead_of_token_error():
    fake = FakeMS(
        trend_error=DiscoveryHTTPError(
            'HTTP 401: {"errors":[{"status":401,"message":"Unauthorized or Bad credentials"}]}',
            401,
        ),
        models_error=DiscoveryHTTPError("HTTP 401: Unauthorized or Bad credentials", 401),
    )
    svc = _ms_service(fake)

    with pytest.raises(DiscoveryError) as excinfo:
        svc.leaderboard("modelscope")
    message = str(excinfo.value)
    assert "MODEL_MODELSCOPE_DISCOVERY_ENDPOINT" in message
    assert "Token" in message
    assert "Unauthorized or Bad credentials" not in message

    search = svc.search("llama", provider="modelscope")
    assert search["errors"], search
    search_message = search["errors"][0]["message"]
    assert "MODEL_MODELSCOPE_DISCOVERY_ENDPOINT" in search_message
    assert "Unauthorized or Bad credentials" not in search_message


def test_hf_403_suggests_discovery_endpoint():
    from app.features.models.discovery import _error_text

    message = _error_text("huggingface", DiscoveryHTTPError("HTTP 403: Forbidden", 403))
    assert "MODEL_HF_DISCOVERY_ENDPOINT" in message
    assert "Token" in message
    assert "Forbidden" not in message
