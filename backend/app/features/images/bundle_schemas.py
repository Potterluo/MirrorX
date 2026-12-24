"""Image domain schemas."""
from __future__ import annotations

import re
from pydantic import BaseModel, Field, field_validator

IMAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$")
BUNDLE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
PLATFORM_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,31}/[a-z0-9][a-z0-9_.-]{0,31}(?:/[a-z0-9][a-z0-9_.-]{0,31})?$")


def clean_platform(value: str | None) -> str | None:
    """Validate an OCI platform selector such as ``linux/arm64`` or ``linux/arm/v7``."""
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    if len(value) > 100 or ".." in value or not PLATFORM_RE.match(value):
        raise ValueError("架构格式应为 os/arch 或 os/arch/variant，例如 linux/amd64、linux/arm/v7")
    return value


class ImageExportRequest(BaseModel):
    source_image: str = Field(min_length=3, max_length=1000)
    bundle_name: str | None = Field(default=None, max_length=100)
    tls_verify: bool = True
    platform: str | None = Field(default=None, max_length=100)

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

    @field_validator("platform")
    @classmethod
    def _platform(cls, value: str | None) -> str | None:
        return clean_platform(value)
