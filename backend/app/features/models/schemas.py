"""Pydantic request schemas for the model artifact domain."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator


REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
REVISION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")
DIR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
RESERVED_DIRS = {"con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9", "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9"}


def clean_repo_id(value: str) -> str:
    value = value.strip()
    if "://" in value or not REPO_RE.match(value) or any(part in {".", ".."} for part in value.split("/")):
        raise ValueError("仓库 ID 格式应为 owner/repository，例如 Qwen/Qwen3-8B")
    return value


def clean_revision(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if not REVISION_RE.match(value) or ".." in value or "//" in value:
        raise ValueError("版本号只能包含字母、数字、点、下划线、短横线和斜杠")
    return value


def clean_patterns(value: list[str]) -> list[str]:
    if len(value) > 64:
        raise ValueError("过滤规则最多 64 条")
    result: list[str] = []
    for item in value:
        item = str(item).strip()
        if not item:
            continue
        if len(item) > 200 or "\x00" in item:
            raise ValueError("单条过滤规则不能超过 200 个字符")
        if item not in result:
            result.append(item)
    return result


def clean_token(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class ModelDownloadRequest(BaseModel):
    provider: Literal["huggingface", "modelscope"]
    repo_id: str = Field(min_length=3, max_length=200)
    revision: str | None = Field(default=None, max_length=200)
    dir_name: str | None = Field(default=None, max_length=120)
    token: str | None = Field(default=None, max_length=4096, repr=False)
    allow_patterns: list[str] = Field(default_factory=list)
    ignore_patterns: list[str] = Field(default_factory=list)

    @field_validator("repo_id")
    @classmethod
    def _repo(cls, value: str) -> str:
        return clean_repo_id(value)

    @field_validator("revision")
    @classmethod
    def _revision(cls, value: str | None) -> str | None:
        return clean_revision(value)

    @field_validator("allow_patterns", "ignore_patterns")
    @classmethod
    def _patterns(cls, value: list[str]) -> list[str]:
        return clean_patterns(value)

    @field_validator("token")
    @classmethod
    def _token(cls, value: str | None) -> str | None:
        return clean_token(value)

    @field_validator("dir_name")
    @classmethod
    def _dir(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not DIR_RE.match(value) or value.lower() in RESERVED_DIRS or value in {".", ".."} or value.startswith("."):
            raise ValueError("目录名只能包含字母、数字、点、下划线和短横线，且不能以点开头")
        return value


class ModelBindRequest(BaseModel):
    provider: Literal["huggingface", "modelscope"]
    repo_id: str = Field(min_length=3, max_length=200)
    revision: str | None = Field(default=None, max_length=200)
    token: str | None = Field(default=None, max_length=4096, repr=False)
    allow_patterns: list[str] = Field(default_factory=list)
    ignore_patterns: list[str] = Field(default_factory=list)

    @field_validator("repo_id")
    @classmethod
    def _repo(cls, value: str) -> str:
        return clean_repo_id(value)

    @field_validator("revision")
    @classmethod
    def _revision(cls, value: str | None) -> str | None:
        return clean_revision(value)

    @field_validator("allow_patterns", "ignore_patterns")
    @classmethod
    def _patterns(cls, value: list[str]) -> list[str]:
        return clean_patterns(value)

    @field_validator("token")
    @classmethod
    def _token(cls, value: str | None) -> str | None:
        return clean_token(value)


class ModelVerifyRequest(BaseModel):
    token: str | None = Field(default=None, max_length=4096, repr=False)

    @field_validator("token")
    @classmethod
    def _token(cls, value: str | None) -> str | None:
        return clean_token(value)
