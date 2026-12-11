"""A database from the standalone notes app can still write after the unified migrations.

That app put three triggers (items_ai, items_au, items_ad) on `items` that feed `items_fts`.
Migration 0013 replaces `items_fts` with `items_search` but only dropped triggers with other
names, so on such a database every insert, update and delete failed with
"no such table: items_fts".
"""

from __future__ import annotations

from pathlib import Path

import aiosqlite
import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

pytestmark = pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)

LEGACY_SCHEMA = (
    Path(__file__).resolve().parents[1] / "data" / "legacy_standalone_sqlite" / "0001_initial.sql"
)


async def _database_from_the_standalone_app(path: Path) -> None:
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(LEGACY_SCHEMA.read_text(encoding="utf-8"))
        await conn.execute(
            "INSERT INTO items (id, title, body, created_at, updated_at) "
            "VALUES ('i1', 'old note', 'body', '2026-01-01', '2026-01-02')"
        )
        await conn.commit()


@pytest.fixture
async def migrated(tmp_path: Path):  # type: ignore[no-untyped-def]
    db = tmp_path / "legacy.db"
    await _database_from_the_standalone_app(db)
    cache = make_cache(str(db))
    await cache.open()
    await cache.migrate()
    yield cache
    await cache.close()


async def test_no_trigger_still_points_at_the_dropped_items_fts(migrated: UnifiedCache) -> None:
    conn = migrated._require_conn()
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%items_fts%'"
    ) as cur:
        assert [row[0] async for row in cur] == []


async def test_a_migrated_legacy_database_can_still_insert_update_and_delete_items(
    migrated: UnifiedCache,
) -> None:
    conn = migrated._require_conn()
    await conn.execute(
        "INSERT INTO items (id, title, body, created_at, updated_at) "
        "VALUES ('i2', 'new note', '', '2026-02-01', '2026-02-01')"
    )
    await conn.execute("UPDATE items SET title = 'renamed' WHERE id = 'i1'")
    await conn.execute("DELETE FROM items WHERE id = 'i2'")
    async with conn.execute("SELECT title FROM items WHERE id = 'i1'") as cur:
        row = await cur.fetchone()
    assert row is not None and row[0] == "renamed"


async def test_search_still_finds_items_after_the_triggers_are_dropped(
    migrated: UnifiedCache,
) -> None:
    conn = migrated._require_conn()
    await conn.execute("UPDATE items SET title = 'quarterly budget' WHERE id = 'i1'")
    async with conn.execute(
        "SELECT count(*) FROM items_search WHERE items_search MATCH 'budget'"
    ) as cur:
        row = await cur.fetchone()
    assert row is not None and row[0] == 1
