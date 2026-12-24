"""Model-domain configuration adapter.

The model modules were proven in ModelDock with a small `Settings` surface
(`hf_endpoint`, `hf_fallback_endpoints`, ...). MirrorX keeps one pydantic
Settings object; this adapter exposes the few model fields without duplicating
configuration or reading env at import-time only.
"""
from __future__ import annotations

import os

from app.config import settings as app_settings


OFFICIAL_HF = "https://huggingface.co"
OFFICIAL_MS = "https://www.modelscope.cn"
BUILTIN_MIRROR = "https://hf-mirror.com"


class ModelSettings:
    @property
    def hf_endpoint(self) -> str | None:
        value = (
            app_settings.MODEL_HF_ENDPOINT
            or os.getenv("HF_ENDPOINT")
            or ""
        ).strip().rstrip("/")
        return value or None

    @property
    def hf_fallback_endpoints(self) -> list[str]:
        primary = self.hf_endpoint or OFFICIAL_HF
        configured = (app_settings.MODEL_HF_FALLBACK_ENDPOINTS or "").strip()
        raw = configured if configured else os.getenv("MODEL_HF_FALLBACK_ENDPOINTS")
        if raw is None or not raw.strip():
            fallbacks = [OFFICIAL_HF] if primary != OFFICIAL_HF else [BUILTIN_MIRROR]
        else:
            cleaned = raw.strip()
            fallbacks = (
                []
                if cleaned.lower() in {"none", "off", "disabled"}
                else [x.strip().rstrip("/") for x in cleaned.split(",") if x.strip()]
            )
        result: list[str] = []
        for item in fallbacks:
            if item and item != primary and item not in result:
                result.append(item)
        return result

    @property
    def modelscope_endpoint(self) -> str | None:
        value = (app_settings.MODEL_MODELSCOPE_ENDPOINT or "").strip().rstrip("/")
        return value or None

    @property
    def discovery_timeout(self) -> int:
        return max(2, int(app_settings.MODEL_DISCOVERY_TIMEOUT or 8))

    @property
    def discovery_cache_ttl(self) -> int:
        return max(0, int(app_settings.MODEL_DISCOVERY_CACHE_TTL or 0))

    @property
    def integrity_timeout(self) -> int:
        return max(5, int(app_settings.MODEL_INTEGRITY_TIMEOUT or 20))


model_settings = ModelSettings()
