"""A read never sees an older snapshot because another request's read is still fetching (D-B1)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(tmp_path / "fresh.db")
    await c.open()
    await c.migrate()
    for i in range(200):
        await c.upsert_item(id=f"seed{i}", source="local", external_id=None, title=f"t{i}")
    yield c
    await c.close()


class _OpenRead:
    """A large read paused between two fetches, as a big read model is while others run."""

    def __init__(self, cache: UnifiedCache) -> None:
        self._cache = cache
        self._started = asyncio.Event()
        self._release = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def _read(self) -> None:
        async with self._cache._require_conn().execute("SELECT id FROM items") as cur:
            await cur.fetchone()
            self._started.set()
            await self._release.wait()
            await cur.fetchall()

    async def __aenter__(self) -> None:
        self._task = asyncio.create_task(self._read())
        await self._started.wait()

    async def __aexit__(self, *exc: object) -> None:
        self._release.set()
        assert self._task is not None
        await self._task


async def test_a_row_committed_while_another_read_is_open_is_read_back(
    cache: UnifiedCache,
) -> None:
    async with _OpenRead(cache):
        await cache.upsert_item(id="new1", source="local", external_id=None, title="Pay rent")
        row = await cache.get_item_row("new1")
    assert row is not None
    assert row["title"] == "Pay rent"


async def test_an_update_while_another_read_is_open_reads_back_the_new_value(
    cache: UnifiedCache,
) -> None:
    async with _OpenRead(cache):
        await cache.upsert_item(id="seed1", source="local", external_id=None, title="Renamed")
        row = await cache.get_item_row("seed1")
    assert row is not None
    assert row["title"] == "Renamed"


async def test_add_item_answers_the_new_item_while_a_large_read_is_open(
    cache: UnifiedCache,
) -> None:
    svc = AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
        clock=lambda: NOW,
    )
    async with _OpenRead(cache):
        item = await svc.add_item(title="Pay rent", is_task=True)
    assert item.title == "Pay rent"
    assert await cache.get_item_row(str(item.id)) is not None


async def test_more_concurrent_reads_than_reader_connections_all_finish(
    cache: UnifiedCache,
) -> None:
    rows = await asyncio.gather(*(cache.get_item_row(f"seed{i}") for i in range(40)))
    assert all(row is not None for row in rows)


async def test_a_read_snapshot_still_ignores_later_writes(cache: UnifiedCache) -> None:
    async with cache.read_snapshot() as view:
        await cache.upsert_item(id="late", source="local", external_id=None, title="Later")
        assert await view.get_item_row("late") is None
    assert await cache.get_item_row("late") is not None
