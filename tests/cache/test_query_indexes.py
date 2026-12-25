"""Hot lookups by project and by plan day use an index, never a full table scan."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.databases import SQLITE_QUERY_PLAN, make_cache

pytestmark = SQLITE_QUERY_PLAN


@pytest.mark.parametrize(
    ("sql", "params"),
    [
        ("SELECT id FROM items WHERE project_id = ?", ("p1",)),
        (
            "SELECT type_id, COUNT(*) AS n FROM records "
            "WHERE project_id = ? AND archived = 0 GROUP BY type_id",
            ("p1",),
        ),
        (
            "SELECT item_id, plan_date, evening FROM item_plans WHERE plan_date <= ?",
            ("2026-12-05",),
        ),
        # Overdue and due-range filters compare the instant of due_at (cache._types.instant).
        ("SELECT id FROM items WHERE julianday(due_at) < julianday(?)", ("2026-12-05",)),
    ],
)
async def test_query_searches_an_index(tmp_path: Path, sql: str, params: tuple[str]) -> None:
    cache = make_cache(str(tmp_path / "notes.db"))
    await cache.open()
    try:
        await cache.migrate()
        async with cache._require_conn().execute(f"EXPLAIN QUERY PLAN {sql}", params) as cur:
            plan = [str(row["detail"]) async for row in cur]
    finally:
        await cache.close()
    assert any(step.startswith("SEARCH") and "INDEX" in step for step in plan), plan
    assert not any(step.startswith("SCAN") for step in plan), plan


async def test_the_activity_log_looks_tags_up_by_key(tmp_path: Path) -> None:
    """Tag events (item_id 'tag:<id>') join tags by primary key, never a scan per row."""
    from notesmcp.cache._change_list import LIST_CHANGES_SQL

    cache = make_cache(str(tmp_path / "notes.db"))
    await cache.open()
    try:
        await cache.migrate()
        sql = LIST_CHANGES_SQL.format(where="WHERE c.id < ?")
        async with cache._require_conn().execute(f"EXPLAIN QUERY PLAN {sql}", (900, 50)) as cur:
            plan = [str(row["detail"]) async for row in cur]
    finally:
        await cache.close()
    assert not any(step.startswith("SCAN t") for step in plan), plan
    assert any(step.startswith("SEARCH t USING") for step in plan), plan


@pytest.mark.parametrize("column", ["created_at", "done_at"])
async def test_the_activity_day_counts_search_an_index(tmp_path: Path, column: str) -> None:
    """Counting by day narrows to the days asked for through an index, not a scan of all items."""
    from datetime import UTC, datetime

    cache = make_cache(str(tmp_path / "notes.db"))
    await cache.open()
    try:
        await cache.migrate()
        sent: list[tuple[str, object]] = []
        real_query = cache._db.query

        def recording(sql: str, params: object = ()) -> object:
            sent.append((sql, params))
            return real_query(sql, params)  # type: ignore[arg-type]

        cache._db.query = recording  # type: ignore[method-assign]
        since = datetime(2026, 12, 1, tzinfo=UTC)
        await cache.count_by_day(column, since=since, zone="Asia/Kolkata")
        cache._db.query = real_query  # type: ignore[method-assign]
        [(sql, params)] = sent
        async with cache._require_conn().execute(f"EXPLAIN QUERY PLAN {sql}", params) as cur:
            plan = [str(row["detail"]) async for row in cur]
    finally:
        await cache.close()
    assert any(step.startswith("SEARCH items USING INDEX") for step in plan), plan
