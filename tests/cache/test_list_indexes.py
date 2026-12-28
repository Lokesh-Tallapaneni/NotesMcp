"""The list, badge and "waiting on" queries use indexes rather than scanning (migration 0028).

Each test captures the SQL the cache really runs and checks its ``EXPLAIN QUERY PLAN``, so a
change to the query or to the index that makes it scan again fails here, on any data size.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.cache.unified import NO_LIMIT, UnifiedCache
from notesmcp.services import tasks as tasks_service
from tests.aggregators import agg_for
from tests.databases import SQLITE_QUERY_PLAN, make_cache

pytestmark = SQLITE_QUERY_PLAN


@pytest.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    for n in range(3):
        await c.upsert_item(
            id=f"I{n}", source="local", external_id=None, title=f"t{n}", is_task=True
        )
    await c.add_dependency(blocker_id="I0", blocked_id="I1")
    yield c
    await c.close()


async def _plans_of(cache: UnifiedCache, call: Any) -> list[str]:
    """Run ``call`` and return the query plan of every SELECT it issued."""
    # Hold one reader for the whole call, so the call's reads all run on the recorded connection.
    async with cache._db.reading():
        conn = cache._require_conn()
        seen: list[tuple[str, Any]] = []
        original = conn.execute

        def recording(sql: str, parameters: Any = None) -> Any:
            if sql.lstrip().upper().startswith("SELECT"):
                seen.append((sql, parameters))
            return original(sql, parameters)

        conn.execute = recording  # type: ignore[method-assign]
        try:
            await call()
        finally:
            conn.execute = original  # type: ignore[method-assign]
        plans: list[str] = []
        for sql, params in seen:
            async with original("EXPLAIN QUERY PLAN " + sql, params or ()) as cur:
                plans.append(" | ".join([str(r["detail"]) async for r in cur]))
    return plans


async def test_migration_creates_both_indexes(cache: UnifiedCache) -> None:
    conn = cache._require_conn()
    async with conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'") as cur:
        names = {str(r["name"]) async for r in cur}
    assert {"idx_dependencies_blocked", "idx_items_state"} <= names


async def test_open_task_count_answers_from_the_index(cache: UnifiedCache) -> None:
    plans = await _plans_of(cache, lambda: cache.count_item_rows(is_task=True, done=False))
    assert plans and "COVERING INDEX idx_items_state" in plans[0], plans


async def test_due_badge_count_answers_from_the_index(cache: UnifiedCache) -> None:
    due = datetime(2026, 1, 1, tzinfo=UTC)
    plans = await _plans_of(
        cache, lambda: cache.count_item_rows(is_task=True, done=False, due_before=due)
    )
    assert "COVERING INDEX idx_items_state" in plans[0], plans


@pytest.mark.parametrize("assigned", [None, True])
async def test_per_source_counts_answer_from_the_index(
    cache: UnifiedCache, assigned: bool | None
) -> None:
    plans = await _plans_of(
        cache,
        lambda: cache.count_items(source="local", assigned_to_me=assigned, include_archived=False),
    )
    assert "COVERING INDEX idx_items_source_state" in plans[0], plans


@pytest.mark.parametrize("include_archived", [True, False])
async def test_tag_counts_read_item_flags_from_an_index(
    cache: UnifiedCache, include_archived: bool
) -> None:
    plans = await _plans_of(
        cache, lambda: cache.count_items_per_tag(include_archived=include_archived)
    )
    assert "COVERING INDEX idx_items_id_state" in plans[0], plans


@pytest.mark.parametrize(
    ("order_by", "index"), [("updated", "idx_items_updated"), ("created", "idx_items_created")]
)
async def test_newest_first_lists_read_in_index_order(
    cache: UnifiedCache, order_by: str, index: str
) -> None:
    plans = await _plans_of(
        cache,
        lambda: cache.find_item_rows(
            order_by=order_by,  # type: ignore[arg-type]
            order="desc",
            limit=30,
            include_archived=True,
            include_snoozed=True,
        ),
    )
    assert f"SCAN items USING INDEX {index}" in plans[0], plans
    assert "TEMP B-TREE" not in plans[0], plans


async def test_snooze_returns_are_found_through_an_index(cache: UnifiedCache) -> None:
    window = (datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC))
    plans = await _plans_of(
        cache,
        lambda: cache.find_item_rows(snoozed_between=window, include_snoozed=True, limit=NO_LIMIT),
    )
    assert "SEARCH items USING INDEX idx_items_snoozed" in plans[0], plans


async def test_newest_first_paging_keeps_a_stable_order(cache: UnifiedCache) -> None:
    conn = cache._require_conn()
    await conn.execute("UPDATE items SET updated_at = '2026-01-01T00:00:00+00:00'")
    first = await cache.find_item_rows(limit=2, include_archived=True)
    last = first[-1]
    rest = await cache.find_item_rows(
        limit=10, include_archived=True, after=(str(last["updated_at"]), str(last["id"]))
    )
    assert [r["id"] for r in first + rest] == ["I2", "I1", "I0"]


async def test_unlinked_mentions_search_the_index_not_every_body(cache: UnifiedCache) -> None:
    plans = await _plans_of(cache, lambda: cache.find_unlinked_mentions("I0", "Draft pricing"))
    assert "VIRTUAL TABLE INDEX" in plans[0] and "SCAN i " not in plans[0] + " ", plans


async def test_waiting_check_looks_up_dependencies_by_blocked_item(cache: UnifiedCache) -> None:
    plans = await _plans_of(
        cache,
        lambda: cache.count_grouped(
            ["status"], day_start=datetime(2026, 1, 1, tzinfo=UTC), zone="UTC", is_task=True
        ),
    )
    joined = " ".join(plans)
    assert "idx_dependencies_blocked (blocked_id=?)" in joined, plans
    assert "SCAN d " not in joined + " ", plans


async def test_ready_filter_looks_up_dependencies_by_blocked_item(cache: UnifiedCache) -> None:
    plans = await _plans_of(cache, lambda: cache.find_item_rows(is_task=True, ready_only=True))
    assert "idx_dependencies_blocked (blocked_id=?)" in plans[0], plans


async def test_the_tasks_text_search_reads_titles_from_the_index(cache: UnifiedCache) -> None:
    """A search finds open tasks through the title index instead of scanning the items table.

    Newer SQLite reads it as a covering index; 3.45 (Ubuntu's Python 3.12) adds row lookups.
    """
    plans = await _plans_of(
        cache,
        lambda: cache.count_item_rows(
            is_task=True, done=False, include_snoozed=True, text_match="t1"
        ),
    )
    assert "USING COVERING INDEX idx_items_task_title" in plans[0] or (
        "USING INDEX idx_items_task_title" in plans[0]
    ), plans
    assert "SCAN items" not in plans[0], plans


async def test_link_titles_are_found_through_an_index(cache: UnifiedCache) -> None:
    plans = await _plans_of(cache, lambda: cache.find_item_ids_by_title(["T0", "t1"]))
    assert "SEARCH items USING INDEX idx_items_title_nocase" in plans[0], plans


async def test_each_actors_latest_change_reads_an_index(cache: UnifiedCache) -> None:
    plans = await _plans_of(cache, cache.get_last_change_by_actor)
    assert "COVERING INDEX idx_item_changes_actor" in plans[0], plans
    assert "TEMP B-TREE" not in plans[0], plans


async def test_one_tags_count_searches_the_tag_index(cache: UnifiedCache) -> None:
    plans = await _plans_of(cache, lambda: cache.count_items_per_tag(tag_ids=["t1"]))
    assert "SEARCH it USING COVERING INDEX idx_item_tags_tag" in plans[0], plans


async def test_the_tab_counts_read_synced_assignees_once(cache: UnifiedCache) -> None:
    agg = agg_for(cache)
    plans = await _plans_of(cache, lambda: tasks_service.tasks_view(agg, q="ada"))
    reads = [plan.split(" | ").count("SCAN s") for plan in plans]
    assert sorted(set(reads)) == [0, 1], plans
