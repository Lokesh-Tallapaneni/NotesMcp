"""``SqliteCacheBase.batch``: several statements in one hand-off to the database thread."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite
import pytest

from notesmcp.cache.unified import UnifiedCache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = UnifiedCache(path=tmp_path / "b.db")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def test_the_aiosqlite_internals_batch_relies_on_are_still_there() -> None:
    # batch() queues onto aiosqlite's worker with Connection._execute and reads Connection._conn.
    assert callable(getattr(aiosqlite.Connection, "_execute", None))
    assert isinstance(getattr(aiosqlite.Connection, "_conn", None), property)


async def test_a_batch_runs_on_the_database_thread(cache: UnifiedCache) -> None:
    def where(conn: sqlite3.Connection) -> tuple[int, int]:
        return threading.get_ident(), int(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])

    thread, count = await cache.batch(where)
    assert thread != threading.get_ident()
    assert count == 0


async def test_a_batch_inside_a_block_rolls_back_with_it(cache: UnifiedCache) -> None:
    def add(conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('k', 'v', '2026-01-01')"
        )

    async with cache.transaction(commit=False):
        await cache.batch(add)
        assert await cache.get_app_setting("k") == "v"
    assert await cache.get_app_setting("k") is None


async def test_one_item_upsert_is_one_hand_off(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    await cache.upsert_item(id="i1", source="s", external_id="e1", title="Old")
    calls: list[Any] = []
    real = aiosqlite.Connection._execute

    async def counted(self: aiosqlite.Connection, fn: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(fn)
        return await real(self, fn, *args, **kwargs)  # type: ignore[no-untyped-call]

    monkeypatch.setattr(aiosqlite.Connection, "_execute", counted)
    async with cache.transaction():
        calls.clear()
        stored = await cache.upsert_item_tracking(id="new", source="s", external_id="e1", title="T")
        # SAVEPOINT, the batch, RELEASE.
        assert len(calls) == 3
    assert stored.item_id == "i1"


async def test_an_upsert_reports_the_row_before_and_after(cache: UnifiedCache) -> None:
    at = datetime(2026, 1, 1, tzinfo=UTC)
    new = await cache.upsert_item_tracking(
        id="i1", source="s", external_id="e1", title="Old", updated_at=at
    )
    assert (new.item_id, new.written, new.before, new.after) == ("i1", True, None, None)

    same = await cache.upsert_item_tracking(
        id="x", source="s", external_id="e1", title="Old", updated_at=at
    )
    assert (same.item_id, same.written, same.after) == ("i1", False, None)
    assert same.before is not None and same.before["title"] == "Old"

    changed = await cache.upsert_item_tracking(
        id="x", source="s", external_id="e1", title="New", updated_at=at
    )
    assert changed.written is True
    assert changed.before is not None and changed.before["title"] == "Old"
    assert changed.after is not None and changed.after["title"] == "New"
    assert "synced_assignee" in changed.after
