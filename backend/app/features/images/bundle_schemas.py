"""Image domain schemas."""
from __future__ import annotations

import re
from pydantic import BaseModel, Field, field_validator

IMAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$")
BUNDLE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")


class ImageExportRequest(BaseModel):
    source_image: str = Field(min_length=3, max_length=1000)
    bundle_name: str | None = Field(default=None, max_length=100)
    tls_verify: bool = True

    @field_validator("source_image")
    @classmethod
    def _source(cls, value: str) -> str:
        value = value.strip()
        if "://" in value or not IMAGE_NAME_RE.match(value) or ".." in value:
            raise ValueError("镜像引用格式不合法，例如 docker.io/library/nginx:latest")
        return value

    @field_validator("bundle_name")
    @classmethod
    def _bundle(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not BUNDLE_NAME_RE.match(value) or ".." in value:
            raise ValueError("离线包名称只能包含字母、数字、点、下划线和短横线")
        return value
