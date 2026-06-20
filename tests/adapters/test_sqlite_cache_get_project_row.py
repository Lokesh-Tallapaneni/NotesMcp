"""Tests for the shared PerBackendSqliteCache.get_project_row primitive."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.adapters.test_sqlite_cache_base import (
    _BACKENDS,
    _Backend,
    _ids,
    _insert_project,
    _open_backend,
)

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_get_project_row_returns_row_for_existing_id(
    tmp_path: Path, backend: _Backend
) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_project(backend, cache, backend.make_project("p1"))
        row = await cache.get_project_row("p1")
        assert row is not None
        assert row["id"] == "p1"
        assert row["name"] == "p1"
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_get_project_row_returns_none_when_missing(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        assert await cache.get_project_row("nope") is None
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_get_project_row_includes_archived_rows(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        archived = backend.make_project("dead")
        archived["archived"] = 1
        await _insert_project(backend, cache, archived)
        row = await cache.get_project_row("dead")
        assert row is not None
        assert row["archived"] == 1
    finally:
        await cache.close()
