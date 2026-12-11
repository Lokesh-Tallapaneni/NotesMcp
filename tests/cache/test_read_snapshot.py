"""read_snapshot(): one point in time on its own read-only connection, never blocking writers."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError
from tests.databases import make_cache


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = make_cache(str(tmp_path / "snap.db"))
    await cache.open()
    await cache.migrate()
    return cache


async def test_a_write_after_the_snapshot_opens_is_not_seen(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    await cache.upsert_item(id="before", source="local", external_id=None, title="before")
    async with cache.read_snapshot() as view:
        await cache.upsert_item(id="after", source="local", external_id=None, title="after")
        async with cache.transaction():
            await cache.set_priority("before", "high")
        assert await view.get_item_row("after") is None
        assert await view.get_priorities() == {}
        assert await cache.get_item_row("after") is not None
    await cache.close()


async def test_a_writer_is_not_held_while_a_snapshot_is_open(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    async with cache.read_snapshot() as view:
        await view.get_item_row("x")
        async with asyncio.timeout(2):
            async with cache.transaction():
                await cache.upsert_item(id="w", source="local", external_id=None, title="w")
    await cache.close()


async def test_the_snapshot_cannot_write(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    async with cache.read_snapshot() as view:
        with pytest.raises((AdapterError, sqlite3.Error)):
            await view.upsert_item(id="nope", source="local", external_id=None, title="nope")
    assert await cache.get_item_row("nope") is None
    await cache.close()


async def test_the_snapshot_connection_is_closed_on_exit(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    async with cache.read_snapshot() as view:
        pass
    with pytest.raises((AdapterError, ValueError, sqlite3.Error)):
        await view.get_item_row("x")
    assert await cache.get_item_row("x") is None
    await cache.close()


async def test_the_snapshot_is_closed_when_the_block_fails(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    with pytest.raises(RuntimeError):
        async with cache.read_snapshot() as view:
            raise RuntimeError("boom")
    with pytest.raises((AdapterError, ValueError, sqlite3.Error)):
        await view.get_item_row("x")
    await cache.close()
