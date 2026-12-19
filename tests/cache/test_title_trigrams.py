"""The title substring fallback reads candidates from a trigram index, kept in step with items."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import ON_POSTGRES, SQLITE_QUERY_PLAN, make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "notes.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _add(cache: UnifiedCache, item_id: str, title: str) -> None:
    await cache._db.execute(
        "INSERT INTO items (id, source, title, created_at, updated_at) "
        "VALUES (?, 'local', ?, '2026-12-20T00:00:00+00:00', '2026-12-20T00:00:00+00:00')",
        (item_id, title),
    )


@SQLITE_QUERY_PLAN
async def test_the_trigram_index_follows_inserts_renames_and_deletes(cache: UnifiedCache) -> None:
    await _add(cache, "a", "Payment for rent")
    await _add(cache, "b", "Groceries")
    await cache._db.execute("UPDATE items SET title = 'Pay the plumber' WHERE id = 'b'")
    await cache._db.execute("DELETE FROM items WHERE id = 'a'")
    sql = "SELECT rowid FROM items_search_titles WHERE title LIKE ?"
    assert len(await cache._db.fetch_all(sql, ("%plumb%",))) == 1
    assert await cache._db.fetch_all(sql, ("%rent%",)) == []
    # Raises when the index and the titles in items disagree.
    await cache._db.execute(
        "INSERT INTO items_search_titles(items_search_titles, rank) VALUES ('integrity-check', 1)"
    )


@SQLITE_QUERY_PLAN
async def test_the_title_fallback_never_scans_items(cache: UnifiedCache) -> None:
    sent: list[tuple[str, object]] = []
    real_query = cache._db.query

    def recording(sql: str, params: object = ()) -> object:
        sent.append((sql, params))
        return real_query(sql, params)  # type: ignore[arg-type]

    cache._db.query = recording  # type: ignore[method-assign]
    await cache._list_matching("payme", limit=5, source=None, title_only=True)
    cache._db.query = real_query  # type: ignore[method-assign]
    [(sql, params)] = sent
    async with cache._require_conn().execute(f"EXPLAIN QUERY PLAN {sql}", params) as cur:
        plan = [str(row["detail"]) async for row in cur]
    assert any("items_search_titles" in step for step in plan), plan
    assert not any(step.startswith("SCAN items") and "VIRTUAL" not in step for step in plan), plan


async def test_postgres_indexes_lower_title_by_trigrams(cache: UnifiedCache) -> None:
    if not ON_POSTGRES:
        pytest.skip("Postgres only")
    rows = await cache._db.fetch_all(
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'items_search_title_trgm'"
    )
    assert rows and "gin_trgm_ops" in str(rows[0][0])
