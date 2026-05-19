"""Tests for the Todoist adapter's cache layer."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.todoist.cache import _Cache

pytestmark = pytest.mark.asyncio


async def test_open_close_idempotent(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "td.db")
    await cache.open()
    await cache.close()
    await cache.close()  # double-close ok


async def test_migrate_records_version(tmp_path: Path) -> None:
    cache = _Cache(path=tmp_path / "td.db")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1]
        await cache.migrate()
        assert await cache.schema_versions() == [1]  # idempotent
    finally:
        await cache.close()
