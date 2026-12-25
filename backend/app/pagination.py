"""Shared pagination query parsing for list endpoints.

Canonical parameters are ``page`` / ``page_size``.  The legacy ``skip`` /
``limit`` pair remains supported as an alias; conflicting combinations are
rejected with HTTP 422 instead of being silently ignored.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Query

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 1000


@dataclass(frozen=True)
class Pagination:
    page: int
    page_size: int
    offset: int

    @property
    def skip(self) -> int:
        return self.offset

    @property
    def limit(self) -> int:
        return self.page_size


def resolve_pagination(
    *,
    page: int | None = None,
    page_size: int | None = None,
    skip: int | None = None,
    limit: int | None = None,
    default_page_size: int = DEFAULT_PAGE_SIZE,
    max_page_size: int = MAX_PAGE_SIZE,
) -> Pagination:
    if page is not None and page < 1:
        raise HTTPException(status_code=422, detail="page 必须大于等于 1。")
    if skip is not None and skip < 0:
        raise HTTPException(status_code=422, detail="skip 必须大于等于 0。")
    if page_size is not None and limit is not None and page_size != limit:
        raise HTTPException(status_code=422, detail="page_size 与 limit 冲突，请只使用其中一种分页参数。")
    size = page_size if page_size is not None else limit
    if size is None:
        size = default_page_size
    if size < 1 or size > max_page_size:
        raise HTTPException(status_code=422, detail=f"每页数量必须在 1 到 {max_page_size} 之间。")
    if page is not None and skip is not None and skip != (page - 1) * size:
        raise HTTPException(status_code=422, detail="page 与 skip 不一致，请只使用其中一种分页参数。")
    if page is not None:
        return Pagination(page=page, page_size=size, offset=(page - 1) * size)
    if skip is not None:
        return Pagination(page=skip // size + 1, page_size=size, offset=skip)
    return Pagination(page=1, page_size=size, offset=0)


def pagination_query(
    page: int | None = Query(None, ge=1, description="Page number (1-based canonical parameter)."),
    page_size: int | None = Query(
        None,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"Items per page (canonical parameter, 1-{MAX_PAGE_SIZE}, default {DEFAULT_PAGE_SIZE}).",
    ),
    skip: int | None = Query(None, ge=0, description="Legacy alias for (page - 1) * page_size."),
    limit: int | None = Query(
        None,
        ge=1,
        le=MAX_PAGE_SIZE,
        description="Legacy alias for page_size.",
    ),
) -> Pagination:
    return resolve_pagination(page=page, page_size=page_size, skip=skip, limit=limit)


PaginationQuery = Annotated[Pagination, Depends(pagination_query)]
