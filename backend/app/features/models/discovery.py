"""Public model discovery: trending boards and cross-platform search.

Hugging Face discovery is queried against the configured primary endpoint and
its fallbacks concurrently, so a slow or unreachable official site does not
block a usable mirror. ModelScope is queried through its public site API.
Nothing here sends a user's access token: discovery only reads public data.
"""

from __future__ import annotations

import copy
import html
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable

import requests

from .catalog import utc_now
from .settings_adapter import ModelSettings as Settings


OFFICIAL_HF = "https://huggingface.co"
OFFICIAL_MS = "https://www.modelscope.cn"
USER_AGENT = "MirrorX/1.2 (model discovery; public endpoints only)"
SEARCH_SORTS = ("downloads", "likes", "updated")
PROVIDERS = ("huggingface", "modelscope")

# Leaderboard sizing. Both upstream official boards are curated Top 10 lists;
# larger boards are filled with a documented secondary ranking (see loaders).
LEADERBOARD_DEFAULT_LIMIT = 10
LEADERBOARD_MIN_LIMIT = 1
LEADERBOARD_MAX_LIMIT = 30
HF_OFFICIAL_TREND_LIMIT = 10
MS_OFFICIAL_TREND_LIMIT = 10
MS_SUPPLEMENT_RECENT_DAYS = 365

TASK_LABELS: dict[str, str] = {
    "text-generation": "文本生成",
    "text-to-image": "文生图",
    "text-to-image-synthesis": "文生图",
    "image-text-to-text": "多模态对话",
    "image-to-image": "图生图",
    "text-to-video": "文生视频",
    "image-to-video": "图生视频",
    "any-to-any": "任意模态",
    "automatic-speech-recognition": "语音识别",
    "auto-speech-recognition": "语音识别",
    "text-to-speech": "语音合成",
    "audio-classification": "音频分类",
    "feature-extraction": "特征提取",
    "image-feature-extraction": "图像特征提取",
    "sentence-similarity": "文本相似度",
    "text-ranking": "重排",
    "reranking": "重排",
    "text-classification": "文本分类",
    "token-classification": "序列标注",
    "question-answering": "问答",
    "zero-shot-classification": "零样本分类",
    "translation": "翻译",
    "summarization": "摘要",
    "object-detection": "目标检测",
    "image-segmentation": "图像分割",
    "image-classification": "图像分类",
    "depth-estimation": "深度估计",
    "voice-activity-detection": "语音活动检测",
    "punctuation": "标点恢复",
    "mask-generation": "掩码生成",
    "unconditional-image-generation": "无条件图像生成",
    "video-classification": "视频分类",
    "video-text-to-text": "视频理解",
}

_FORMAT_TAG_RE = re.compile(
    r"^(gguf|safetensors|awq|gptq|fp8|w4a8|w8a8|int4|int8|onnx|pytorch|pytorch-hub|transformers|tensorflow|tf|flax|jax|diffusers|mlx|openvino|tensorrt|timm|vllm|sglang|peft|lora|adapter|sentence-transformers)$",
    re.IGNORECASE,
)


class DiscoveryError(Exception):
    """A user-facing discovery failure."""


class DiscoveryHTTPError(DiscoveryError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _iso_datetime(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.isdigit():
            return _iso_datetime(int(text))
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            return None
    return None


def task_label(task: str | None) -> str:
    if not task:
        return "通用模型"
    return TASK_LABELS.get(task, task.replace("_", " ").replace("-", " "))


def clean_description(value: Any, limit: int = 230) -> str:
    if not value:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[#*_`>|]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _format_tags(tags: list[Any], library: str | None = None) -> list[str]:
    result: list[str] = []
    for raw in [*tags, library]:
        if not isinstance(raw, str):
            continue
        value = raw.strip()
        if value and _FORMAT_TAG_RE.match(value) and value.lower() not in {r.lower() for r in result}:
            result.append(value.lower() if len(value) <= 8 else value)
        if len(result) >= 3:
            break
    return result


def normalize_hf(raw: dict[str, Any]) -> dict[str, Any] | None:
    repo_id = str(raw.get("id") or raw.get("modelId") or "").strip()
    if "/" not in repo_id:
        return None
    author, name = repo_id.split("/", 1)
    tags = [tag for tag in (raw.get("tags") or []) if isinstance(tag, str)]
    pipeline_tag = raw.get("pipeline_tag") or next((t for t in tags if t in TASK_LABELS), None)
    gated_raw = raw.get("gated")
    if isinstance(gated_raw, str):
        gated = gated_raw.strip().lower() not in {"", "false", "none", "0"}
    else:
        gated = bool(gated_raw)
    raw_likes = _to_int(raw.get("likes"))
    raw_downloads = _to_int(raw.get("downloads"))
    raw_trending = _to_int(raw.get("trendingScore"))
    return {
        "id": repo_id,
        "provider": "huggingface",
        "provider_label": "Hugging Face",
        "author": author,
        "name": name,
        "url": f"https://huggingface.co/{repo_id}",
        "downloads": raw_downloads if raw_downloads is not None and raw_downloads >= 0 else None,
        "likes": raw_likes if raw_likes is not None and raw_likes >= 0 else None,
        "stars": None,
        "trending_score": raw_trending if raw_trending is not None and raw_trending >= 0 else None,
        "task": pipeline_tag or None,
        "task_label": task_label(pipeline_tag),
        "tags": _format_tags(tags, raw.get("library_name") if isinstance(raw.get("library_name"), str) else None),
        "gated": gated,
        "description": "",
        "updated_at": _iso_datetime(raw.get("lastModified") or raw.get("createdAt")),
    }


def normalize_modelscope(raw: dict[str, Any]) -> dict[str, Any] | None:
    owner = str(raw.get("Path") or "").strip().strip("/")
    name = str(raw.get("Name") or "").strip()
    fallback_id = str(raw.get("ModelId") or "").strip()
    if owner and name:
        repo_id = f"{owner}/{name}"
    elif "/" in fallback_id:
        repo_id = fallback_id
        owner, name = repo_id.split("/", 1)
    else:
        return None
    tasks = raw.get("Tasks") or []
    task = None
    if isinstance(tasks, list):
        for item in tasks:
            if isinstance(item, dict) and item.get("Name"):
                task = str(item["Name"])
                break
    tags: list[str] = []
    for value in [*(raw.get("Libraries") or []), *(raw.get("Tags") or [])]:
        if isinstance(value, str) and value.strip() and value.strip().lower() not in {t.lower() for t in tags}:
            tags.append(value.strip())
        if len(tags) >= 3:
            break
    accessible = raw.get("IsAccessible")
    gated = accessible is False or accessible == 0 or str(accessible).strip().lower() == "false"
    return {
        "id": repo_id,
        "provider": "modelscope",
        "provider_label": "ModelScope",
        "author": owner,
        "name": name,
        "url": f"https://www.modelscope.cn/models/{repo_id}",
        "downloads": _to_int(raw.get("Downloads")),
        "likes": None,
        "stars": _to_int(raw.get("Stars")),
        "trending_score": None,
        "task": task or None,
        "task_label": task_label(task),
        "tags": tags,
        "gated": gated,
        "description": clean_description(raw.get("Description") or raw.get("ReadMeTips")),
        "updated_at": _iso_datetime(raw.get("LastUpdatedTime") or raw.get("GmtModified") or raw.get("CreatedTime")),
    }


def _sort_key(sort: str) -> Callable[[dict[str, Any]], float]:
    if sort == "likes":
        return lambda item: float(item.get("likes") if item.get("likes") is not None else (item.get("stars") or 0))
    if sort == "updated":
        def key(item: dict[str, Any]) -> float:
            raw = item.get("updated_at")
            if not raw:
                return 0.0
            try:
                return datetime.fromisoformat(raw).timestamp()
            except (ValueError, TypeError):
                return 0.0

        return key
    return lambda item: float(item.get("downloads") or 0)


def sort_items(items: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    # Python's sort is stable, so ties keep the providers' own popularity order.
    return sorted(items, key=_sort_key(sort), reverse=True)


def _error_text(provider: str, exc: BaseException) -> str:
    label = "Hugging Face" if provider == "huggingface" else "ModelScope"
    raw = str(exc).strip() or type(exc).__name__
    lower = raw.lower()
    status = getattr(exc, "status", None)
    auth_error = status in (401, 403) or bool(re.search(r"\bHTTP\s+(401|403)\b", raw))
    if auth_error:
        env_name = (
            "MODEL_HF_DISCOVERY_ENDPOINT"
            if provider == "huggingface"
            else "MODEL_MODELSCOPE_DISCOVERY_ENDPOINT"
        )
        code = status if status in (401, 403) else "401/403"
        return (
            f"{label} 发现接口返回 {code}（无权访问）。公开热榜与搜索不需要 Token，"
            f"当前端点可能是不支持发现 API 的镜像站。请把 {env_name} 指向官方或支持发现 API 的端点"
            "（模型下载仍可继续使用当前镜像端点）。"
        )
    if any(token in lower for token in ("429", "too many requests", "rate limit")):
        return f"{label} 当前触发请求频率限制（429），请稍后重试，或配置可用的镜像端点。"
    if any(token in lower for token in ("timeout", "timed out")):
        return f"连接 {label} 超时，请检查服务器网络或镜像端点配置。"
    if any(token in lower for token in ("connection", "ssl", "eof", "name or service not known", "temporary failure", "reset")):
        return f"无法连接 {label}，请检查服务器网络、DNS 或镜像端点配置。"
    if "not found" in lower or "404" in lower:
        return f"{label} 的发现接口不可用（404），请稍后重试。"
    if "500" in lower or "502" in lower or "503" in lower or "504" in lower:
        return f"{label} 服务暂时不可用，请稍后重试。"
    return f"{label} 暂时不可用：{raw[:180]}"


def _join_notices(*notices: Any) -> str:
    """Join non-empty notices, keeping any existing cache/stale warning."""
    parts: list[str] = []
    for notice in notices:
        text = str(notice or "").strip()
        if text and text not in parts:
            parts.append(text)
    return " ".join(parts)


class DiscoveryService:
    def __init__(self, settings: Settings):
        self.settings = settings
        configured_hf = getattr(settings, "hf_discovery_endpoints", None)
        if configured_hf is not None:
            candidates_hf = list(configured_hf)
        else:
            primary = (settings.hf_endpoint or os.getenv("MODEL_HF_ENDPOINT") or os.getenv("HF_ENDPOINT") or OFFICIAL_HF).rstrip("/")
            candidates_hf = [primary, *settings.hf_fallback_endpoints]
        self.hf_endpoints: list[str] = []
        for endpoint in candidates_hf:
            clean = (endpoint or "").strip().rstrip("/")
            if clean and clean not in self.hf_endpoints:
                self.hf_endpoints.append(clean)
        if not self.hf_endpoints:
            self.hf_endpoints = [OFFICIAL_HF]
        modelscope_discovery = getattr(settings, "modelscope_discovery_endpoint", None)
        self.modelscope_endpoint = (
            modelscope_discovery or getattr(settings, "modelscope_endpoint", None) or OFFICIAL_MS
        ).rstrip("/")
        self._cache: dict[str, dict[str, Any]] = {}
        self._cache_lock = threading.Lock()
        self._timeout = max(2, int(settings.discovery_timeout))
        self._ttl = max(0, int(settings.discovery_cache_ttl))

    # ---------- HTTP helpers ----------

    def _timeout_pair(self) -> tuple[float, float]:
        return (min(3.0, float(self._timeout)), float(self._timeout))

    def _get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        try:
            response = requests.get(
                url,
                params=params,
                timeout=self._timeout_pair(),
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            )
        except requests.RequestException as exc:
            raise DiscoveryHTTPError(f"{type(exc).__name__}: {exc}") from exc
        return self._parse_response(response)

    def _put_json(self, url: str, payload: dict[str, Any]) -> Any:
        try:
            response = requests.put(
                url,
                json=payload,
                timeout=self._timeout_pair(),
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            )
        except requests.RequestException as exc:
            raise DiscoveryHTTPError(f"{type(exc).__name__}: {exc}") from exc
        return self._parse_response(response)

    @staticmethod
    def _parse_response(response: requests.Response) -> Any:
        if response.status_code != 200:
            snippet = response.content.decode("utf-8", errors="replace")[:220]
            raise DiscoveryHTTPError(f"HTTP {response.status_code}: {snippet}", response.status_code)
        try:
            # ModelScope responses can omit a correct charset, so decode UTF-8
            # explicitly instead of trusting requests' latin-1 guess.
            return json.loads(response.content.decode("utf-8", errors="replace"))
        except (ValueError, UnicodeError) as exc:
            raise DiscoveryHTTPError(f"响应解析失败：{type(exc).__name__}") from exc

    def _hf_race(self, label: str, loader: Callable[[str], dict[str, Any]]) -> tuple[dict[str, Any], str, int]:
        """Query all configured HF endpoints concurrently and take the first usable one."""
        errors: list[tuple[str, BaseException]] = []
        pool = ThreadPoolExecutor(max_workers=max(1, len(self.hf_endpoints)), thread_name_prefix="mirrorx-hf-discovery")
        futures = {pool.submit(loader, endpoint): endpoint for endpoint in self.hf_endpoints}
        try:
            for future in as_completed(futures):
                endpoint = futures[future]
                try:
                    data = future.result()
                except BaseException as exc:  # preserve the cause for a helpful final error
                    errors.append((endpoint, exc))
                    continue
                index = self.hf_endpoints.index(endpoint)
                pool.shutdown(wait=False, cancel_futures=True)
                return data, endpoint, index
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        # All endpoints failed. Prefer a rate-limit error if present because it
        # is the most actionable one; otherwise surface the last error.
        best = next((item for item in errors if any(k in str(item[1]).lower() for k in ("429", "rate limit", "too many requests"))), None)
        chosen = best or (errors[-1] if errors else ("", DiscoveryError(f"{label} 暂时不可用")))
        raise DiscoveryHTTPError(str(chosen[1]), getattr(chosen[1], "status", None))

    def _cache_get(self, key: str) -> dict[str, Any] | None:
        with self._cache_lock:
            entry = self._cache.get(key)
            return copy.deepcopy(entry) if entry else None

    def _cached(self, key: str, refresh: bool, loader: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        entry = self._cache_get(key)
        now = time.monotonic()
        if entry and not refresh and (now - entry["stored_at"]) < self._ttl:
            result = copy.deepcopy(entry["result"])
            result["cached"] = True
            result["stale"] = False
            return result
        try:
            result = loader()
        except Exception as exc:
            if entry:
                result = copy.deepcopy(entry["result"])
                result["cached"] = True
                result["stale"] = True
                result["notice"] = _error_text(result.get("provider", "huggingface"), exc) + " 当前展示最近一次缓存。"
                return result
            raise
        result.setdefault("fetched_at", utc_now())
        result["cached"] = False
        result["stale"] = False
        result.pop("notice", None)
        with self._cache_lock:
            self._cache[key] = {"stored_at": now, "result": copy.deepcopy(result)}
        return result

    # ---------- Hugging Face ----------

    @staticmethod
    def _hf_trending_items(data: Any) -> list[dict[str, Any]]:
        """Extract raw model entries from a /api/trending payload."""
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if not isinstance(data, dict):
            return []
        raw_items: list[dict[str, Any]] = []
        for item in data.get("recentlyTrending") or []:
            if not isinstance(item, dict):
                continue
            repo_type = item.get("repoType")
            if repo_type and repo_type != "model":
                continue
            repo_data = item.get("repoData")
            if isinstance(repo_data, dict):
                raw_items.append(repo_data)
        return raw_items

    @staticmethod
    def _dedupe_hf_raw(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep usable public raw HF entries, de-duplicated, in first-seen order."""
        seen: set[str] = set()
        result: list[dict[str, Any]] = []
        for item in items:
            repo_id = str(item.get("id") or item.get("modelId") or "").strip()
            # Private or malformed entries can never be normalized into a
            # board item, so they must not consume one of the requested slots.
            if not repo_id or "/" not in repo_id or item.get("private"):
                continue
            key = repo_id.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result

    def _hf_models_trending(self, endpoint: str, limit: int) -> list[dict[str, Any]]:
        """Numeric trendingScore ordering of public models (secondary ranking)."""
        data = self._get_json(
            f"{endpoint}/api/models",
            {"sort": "trendingScore", "direction": -1, "limit": limit},
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def _hf_trending_raw(self, endpoint: str, limit: int) -> list[dict[str, Any]]:
        """Return up to ``limit`` HF trending entries in a stable order.

        The official /api/trending board is curated (effectively Top 10), and
        mirrors can reject large ``limit`` values with HTTP 400. It is
        therefore requested with at most 10 entries. Whenever more entries are
        wanted (limit > 10) or the official payload is short/empty/failed, the
        remainder is filled from /api/models sorted by trendingScore and
        de-duplicated by repo id; official entries always stay first.
        """
        limit = max(1, int(limit))
        official_cap = min(limit, HF_OFFICIAL_TREND_LIMIT)
        official: list[dict[str, Any]] = []
        try:
            data = self._get_json(
                f"{endpoint}/api/trending",
                {"type": "model", "limit": official_cap},
            )
        except DiscoveryHTTPError as exc:
            # Boards up to 10 keep the historical behaviour: only
            # unsupported/missing endpoints fall back. Larger boards must be
            # resilient to any /api/trending failure because /api/models can
            # still serve a full trendingScore ranking.
            if exc.status not in {400, 404, 405} and limit <= HF_OFFICIAL_TREND_LIMIT:
                raise
        else:
            official = self._dedupe_hf_raw(self._hf_trending_items(data))[:official_cap]
        if len(official) >= limit:
            return official[:limit]
        # Short official payload (or limit > 10, or a failed /api/trending):
        # fill the remainder from the trendingScore-sorted list.
        try:
            supplement = self._hf_models_trending(endpoint, limit)
        except Exception:
            if official:
                # Never lose an already usable official board because the
                # secondary ranking endpoint is temporarily unavailable.
                return official
            raise
        return self._dedupe_hf_raw([*official, *supplement])[:limit]

    def _hf_leaderboard(self, limit: int, refresh: bool) -> dict[str, Any]:
        key = f"leaderboard:huggingface:{limit}"

        def load() -> dict[str, Any]:
            def attempt(endpoint: str) -> dict[str, Any]:
                raw_items = self._hf_trending_raw(endpoint, limit)
                items: list[dict[str, Any]] = []
                seen: set[tuple[str, str]] = set()
                for raw in raw_items:
                    if raw.get("private"):
                        continue
                    item = normalize_hf(raw)
                    if item is None:
                        continue
                    dedupe_key = (item["provider"], item["id"])
                    if dedupe_key in seen:
                        continue
                    seen.add(dedupe_key)
                    items.append(item)
                    if len(items) >= limit:
                        break
                if not items:
                    raise DiscoveryHTTPError("Hugging Face 热榜暂时没有可用模型")
                # The official /api/trending board is at most Top 10, so any
                # item beyond 10 necessarily came from the trendingScore fill.
                supplemented = limit > HF_OFFICIAL_TREND_LIMIT and len(items) > HF_OFFICIAL_TREND_LIMIT
                return {
                    "items": items,
                    "official_limit": HF_OFFICIAL_TREND_LIMIT,
                    "supplemented": supplemented,
                    "source": {
                        "provider": "huggingface",
                        "endpoint": endpoint,
                        "fallback_used": False,
                        "official_limit": HF_OFFICIAL_TREND_LIMIT,
                        "supplemented": supplemented,
                        "supplement_sort": "trendingScore" if supplemented else None,
                    },
                }

            data, endpoint, index = self._hf_race("Hugging Face", attempt)
            source = dict(data["source"])
            source["endpoint"] = endpoint
            source["fallback_used"] = index > 0
            return {
                "provider": "huggingface",
                "items": data["items"],
                "source": source,
                "official_limit": data["official_limit"],
                "supplemented": data["supplemented"],
            }

        try:
            return self._cached(key, refresh, load)
        except Exception as exc:
            raise DiscoveryError(_error_text("huggingface", exc)) from exc

    def _hf_search(self, query: str, sort: str, limit: int, refresh: bool) -> dict[str, Any]:
        sort_map = {"downloads": "downloads", "likes": "likes", "updated": "lastModified"}
        key = f"search:huggingface:{sort}:{limit}:{query.casefold()}"

        def load() -> dict[str, Any]:
            def attempt(endpoint: str) -> dict[str, Any]:
                raw = self._get_json(
                    f"{endpoint}/api/models",
                    {"search": query, "sort": sort_map[sort], "direction": -1, "limit": limit},
                )
                if not isinstance(raw, list):
                    raise DiscoveryHTTPError("Hugging Face 搜索响应格式异常")
                items: list[dict[str, Any]] = []
                for entry in raw:
                    if not isinstance(entry, dict) or entry.get("private"):
                        continue
                    item = normalize_hf(entry)
                    if item is not None:
                        items.append(item)
                return {"items": items}

            data, endpoint, index = self._hf_race("Hugging Face", attempt)
            return {
                "provider": "huggingface",
                "items": data["items"],
                "source": {"provider": "huggingface", "endpoint": endpoint, "fallback_used": index > 0},
            }

        try:
            return self._cached(key, refresh, load)
        except Exception as exc:
            raise DiscoveryError(_error_text("huggingface", exc)) from exc

    # ---------- ModelScope ----------

    def _ms_query(self, name: str, sort_by: str, limit: int) -> list[dict[str, Any]]:
        payload = {
            "PageSize": limit,
            "PageNumber": 1,
            "SortBy": sort_by,
            "Target": "",
            "SingleCriterion": [],
            "Name": name,
        }
        data = self._put_json(f"{self.modelscope_endpoint}/api/v1/dolphin/models", payload)
        if not isinstance(data, dict):
            raise DiscoveryHTTPError("ModelScope 响应格式异常")
        if data.get("Success") is False or (data.get("Code") not in (None, 200)):
            raise DiscoveryHTTPError(f"ModelScope API 返回错误：{data.get('Message') or data.get('Code')}")
        model = ((data.get("Data") or {}).get("Model") or {}) if isinstance(data.get("Data"), dict) else {}
        raw_items = model.get("Models") or []
        return [item for item in raw_items if isinstance(item, dict)] if isinstance(raw_items, list) else []

    def _ms_trending_raw(self) -> list[dict[str, Any]]:
        """ModelScope's official model trend list (GET /api/v1/trend?Type=model).

        The response is a curated Top 10 list of public models; each entry
        carries the full model card under ``Trends[].Card``.
        """
        data = self._get_json(
            f"{self.modelscope_endpoint}/api/v1/trend",
            {"Type": "model"},
        )
        if not isinstance(data, dict):
            raise DiscoveryHTTPError("ModelScope 趋势榜响应格式异常")
        if data.get("Success") is False or (data.get("Code") not in (None, 200)):
            raise DiscoveryHTTPError(f"ModelScope API 返回错误：{data.get('Message') or data.get('Code')}")
        trend_data = data.get("Data") or {}
        if not isinstance(trend_data, dict):
            raise DiscoveryHTTPError("ModelScope 趋势榜响应格式异常")
        cards: list[dict[str, Any]] = []
        for item in trend_data.get("Trends") or []:
            if not isinstance(item, dict):
                continue
            card = item.get("Card")
            if isinstance(card, dict):
                cards.append(card)
        return cards

    def _ms_leaderboard(self, limit: int, refresh: bool) -> dict[str, Any]:
        key = f"leaderboard:modelscope:{limit}"

        def load() -> dict[str, Any]:
            # Official curated Trending models first (a Top 10, kept in its
            # original order). Only when more than 10 are requested, fill the
            # remainder from the downloads-ranked model query.
            raw_items = self._ms_trending_raw()
            items: list[dict[str, Any]] = []
            seen: set[tuple[str, str]] = set()
            for raw in raw_items:
                item = normalize_modelscope(raw)
                if item is None:
                    continue
                dedupe_key = (item["provider"], item["id"])
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
                items.append(item)
                if len(items) >= limit:
                    break
            if not items:
                raise DiscoveryHTTPError("ModelScope 热榜暂时没有可用模型")
            official_count = len(items)
            supplemented = False
            errors: list[dict[str, str]] = []
            if limit > MS_OFFICIAL_TREND_LIMIT and len(items) < limit:
                try:
                    # All-time DownloadsCount is dominated by old iic models. Fill
                    # the remainder with recently updated, high-star models instead
                    # so the board stays diverse and current.
                    extra_items = self._ms_query("", "StarsCount", max(limit * 2, 50))
                except Exception as exc:
                    # The official board stays usable even when the ranking
                    # supplement request fails.
                    extra_items = []
                    errors.append({"provider": "modelscope", "message": _error_text("modelscope", exc)})
                official_timestamps: list[float] = []
                for item in items:
                    raw_updated = item.get("updated_at")
                    if not raw_updated:
                        continue
                    try:
                        official_timestamps.append(
                            datetime.fromisoformat(str(raw_updated).replace("Z", "+00:00")).timestamp()
                        )
                    except (TypeError, ValueError):
                        continue
                reference_ts = max(official_timestamps) if official_timestamps else time.time()
                cutoff_ts = reference_ts - MS_SUPPLEMENT_RECENT_DAYS * 86400
                for raw in extra_items:
                    if len(items) >= limit:
                        break
                    item = normalize_modelscope(raw)
                    if item is None:
                        continue
                    raw_updated = item.get("updated_at")
                    if not raw_updated:
                        continue
                    try:
                        updated_ts = datetime.fromisoformat(str(raw_updated).replace("Z", "+00:00")).timestamp()
                    except (TypeError, ValueError):
                        continue
                    if updated_ts < cutoff_ts:
                        continue
                    dedupe_key = (item["provider"], item["id"])
                    if dedupe_key in seen:
                        continue
                    seen.add(dedupe_key)
                    items.append(item)
                    supplemented = True
            source: dict[str, Any] = {
                "provider": "modelscope",
                "endpoint": self.modelscope_endpoint,
                "fallback_used": False,
                "official_limit": MS_OFFICIAL_TREND_LIMIT,
                "official_count": official_count,
                "supplemented": supplemented,
                "supplement_sort": "stars" if limit > MS_OFFICIAL_TREND_LIMIT else None,
            }
            result: dict[str, Any] = {
                "provider": "modelscope",
                "items": items,
                "source": source,
                "official_limit": MS_OFFICIAL_TREND_LIMIT,
                "supplemented": supplemented,
            }
            if errors:
                result["errors"] = errors
            return result

        try:
            return self._cached(key, refresh, load)
        except Exception as exc:
            raise DiscoveryError(_error_text("modelscope", exc)) from exc

    def _ms_search(self, query: str, sort: str, limit: int, refresh: bool) -> dict[str, Any]:
        sort_map = {"downloads": "DownloadsCount", "likes": "StarsCount", "updated": "GmtModified"}
        key = f"search:modelscope:{sort}:{limit}:{query.casefold()}"

        def load() -> dict[str, Any]:
            raw_items = self._ms_query(query, sort_map[sort], limit)
            items: list[dict[str, Any]] = []
            for raw in raw_items:
                item = normalize_modelscope(raw)
                if item is not None:
                    items.append(item)
            return {
                "provider": "modelscope",
                "items": items,
                "source": {"provider": "modelscope", "endpoint": self.modelscope_endpoint, "fallback_used": False},
            }

        try:
            return self._cached(key, refresh, load)
        except Exception as exc:
            raise DiscoveryError(_error_text("modelscope", exc)) from exc

    # ---------- public API ----------

    def leaderboard(self, provider: str, limit: int = 10, refresh: bool = False) -> dict[str, Any]:
        # Up to 30 items per platform: the official boards provide a Top 10,
        # larger boards are explicitly supplemented with a secondary ranking.
        limit = max(LEADERBOARD_MIN_LIMIT, min(LEADERBOARD_MAX_LIMIT, int(limit)))
        if provider == "huggingface":
            result = self._hf_leaderboard(limit, refresh)
            result.setdefault("official_limit", HF_OFFICIAL_TREND_LIMIT)
            result.setdefault("supplemented", False)
            if limit > HF_OFFICIAL_TREND_LIMIT:
                if result.get("supplemented"):
                    notice = "Hugging Face 官方趋势榜最多提供 Top 10，超出的部分按 trendingScore 排序补足。"
                else:
                    count = len(result.get("items") or [])
                    notice = f"Hugging Face 热榜当前可用模型不足 {limit} 条，已返回 {count} 条。"
                result["notice"] = _join_notices(result.get("notice"), notice)
        elif provider == "modelscope":
            result = self._ms_leaderboard(limit, refresh)
            result.setdefault("official_limit", MS_OFFICIAL_TREND_LIMIT)
            result.setdefault("supplemented", False)
            if limit > MS_OFFICIAL_TREND_LIMIT:
                count = len(result.get("items") or [])
                if result.get("errors"):
                    notice = "ModelScope 官方趋势仅提供 Top 10，按近期收藏热度补足热门模型失败，已保留官方趋势结果。"
                elif result.get("supplemented"):
                    notice = "ModelScope 官方趋势仅提供 Top 10，其余按近期收藏热度补足。"
                else:
                    notice = f"ModelScope 官方趋势仅提供 Top 10，按近期收藏热度补足后当前仅返回 {count}/{limit} 条可用模型。"
                result["notice"] = _join_notices(result.get("notice"), notice)
        else:
            raise DiscoveryError("未知的模型来源。")
        result["limit"] = limit
        result["provider"] = provider
        result["fetched_at"] = result.get("fetched_at") or utc_now()
        return result

    def search(
        self,
        query: str = "",
        provider: str = "all",
        sort: str = "downloads",
        limit: int = 12,
        refresh: bool = False,
    ) -> dict[str, Any]:
        query = (query or "").strip()[:100]
        limit = max(1, min(24, int(limit)))
        if sort not in SEARCH_SORTS:
            sort = "downloads"
        if provider not in ("all", *PROVIDERS):
            raise DiscoveryError("未知的模型来源。")

        def run_one(name: str) -> dict[str, Any]:
            if name == "huggingface":
                return self._hf_search(query, sort, limit, refresh)
            return self._ms_search(query, sort, limit, refresh)

        targets = list(PROVIDERS) if provider == "all" else [provider]
        items: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        sources: list[dict[str, Any]] = []
        fetched: list[str] = []
        notices: list[str] = []
        if len(targets) == 1:
            try:
                result = run_one(targets[0])
            except Exception as exc:
                errors.append({"provider": targets[0], "message": _error_text(targets[0], exc)})
                result = None
            results = [result] if result else []
        else:
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="mirrorx-discovery") as pool:
                futures = {pool.submit(run_one, name): name for name in targets}
                results = []
                for future in as_completed(futures):
                    name = futures[future]
                    try:
                        results.append(future.result())
                    except Exception as exc:
                        errors.append({"provider": name, "message": _error_text(name, exc)})
        for result in results:
            if not result:
                continue
            provider_items = result.get("items") or []
            items.extend(provider_items)
            sources.append(
                {
                    **(result.get("source") or {}),
                    "cached": bool(result.get("cached")),
                    "stale": bool(result.get("stale")),
                    "notice": result.get("notice") or "",
                    "count": len(provider_items),
                }
            )
            fetched.append(result.get("fetched_at") or utc_now())
            if result.get("notice"):
                notices.append(result["notice"])
        items = sort_items(items, sort)[:limit]
        return {
            "query": query,
            "provider": provider,
            "sort": sort,
            "limit": limit,
            "items": items,
            "errors": errors,
            "sources": sources,
            "fetched_at": max(fetched) if fetched else utc_now(),
            "cached": bool(sources) and all(item.get("cached") for item in sources),
            "stale": any(item.get("stale") for item in sources),
            "notice": " ".join(notices),
        }
