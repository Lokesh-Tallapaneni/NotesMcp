"""UnifiedCache.verify_write_path: proves the schema can take an item write and keeps nothing."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache
from tests.legacy_standalone_db import make_standalone_app_database


async def _counts(cache: UnifiedCache) -> dict[str, int]:
    conn = cache._require_conn()
    out: dict[str, int] = {}
    for table in ("items", "item_changes", "item_tags", "tags", "items_search"):
        async with conn.execute(f"SELECT count(*) FROM {table}") as cur:
            out[table] = (await cur.fetchone())[0]
    return out


async def test_a_healthy_database_passes_and_keeps_nothing(tmp_path: Path) -> None:
    cache = make_cache(str(tmp_path / "n.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(id="real", source="local", external_id=None, title="kept")
        before = await _counts(cache)
        assert await cache.verify_write_path() is None
        assert await _counts(cache) == before
        assert await cache.verify_write_path() is None, "can be repeated"
        assert await _counts(cache) == before
    finally:
        await cache.close()


@pytest.mark.sqlite_only(reason="breaks writes with a SQLite trigger")
async def test_a_database_whose_writes_fail_is_reported_broken(tmp_path: Path) -> None:
    cache = make_cache(str(tmp_path / "broken.db"))
    await cache.open()
    await cache.migrate()
    try:
        conn = cache._require_conn()
        await conn.execute(
            "CREATE TRIGGER stale_items_ai AFTER INSERT ON items BEGIN "
            "INSERT INTO items_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body); END"
        )
        problem = await cache.verify_write_path()
        assert problem is not None and "items_fts" in problem
        async with conn.execute("SELECT count(*) FROM items") as cur:
            assert (await cur.fetchone())[0] == 0, "the failed probe left nothing behind"
        # the connection is usable again: no transaction was left open
        assert await cache.verify_write_path() is not None
    finally:
        await cache.close()


async def test_a_database_first_built_by_the_legacy_adapter_is_repaired_by_the_migrations(
    tmp_path: Path,
) -> None:
    path = tmp_path / "mixed.db"
    await make_standalone_app_database(path)
    cache = make_cache(str(path))
    await cache.open()
    await cache.migrate()
    try:
        assert await cache.verify_write_path() is None
    finally:
        await cache.close()


async def test_the_probe_waits_for_a_writer_that_finishes_soon(tmp_path: Path) -> None:
    path = tmp_path / "busy.db"
    cache = make_cache(str(path))
    await cache.open()
    await cache.migrate()

    def hold_the_write_lock() -> None:
        other = sqlite3.connect(path, isolation_level=None)
        other.execute("BEGIN IMMEDIATE")
        time.sleep(0.6)
        other.execute("ROLLBACK")
        other.close()

    thread = threading.Thread(target=hold_the_write_lock)
    thread.start()
    time.sleep(0.15)
    try:
        assert await cache.verify_write_path() is None
    finally:
        thread.join()
        await cache.close()
