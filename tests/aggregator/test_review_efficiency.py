"""Aggregator review, efficiency claims P1, P3, P6, P7, P8: measured, not assumed.

See claudedocs/aggregator-review.md. Statements are counted with SQLite's trace hook.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.services.agent_context import agent_context
from tests.aggregator.test_background_sync import _FakeSource, _make_service
from tests.web.conftest import _build_aggregator


async def _statements(svc: AggregatorService, run: Callable[[], Awaitable[object]]) -> list[str]:
    conn = svc.cache._require_conn()
    seen: list[str] = []
    await conn.set_trace_callback(seen.append)
    try:
        await run()
    finally:
        await conn.set_trace_callback(None)
    return [
        s for s in seen if s.lstrip().upper().startswith(("SELECT", "INSERT", "UPDATE", "DELETE"))
    ]


class _SlowSource(_FakeSource):
    """A source whose sync takes a moment and notes how many syncs overlap."""

    active = 0
    peak = 0

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        type(self).active += 1
        type(self).peak = max(type(self).peak, type(self).active)
        try:
            await asyncio.sleep(0.15)
            return await super().sync(since=since, identity=identity)
        finally:
            type(self).active -= 1


async def test_p6_the_background_tick_syncs_stale_sources_at_the_same_time(tmp_path: Path) -> None:
    from notesmcp.aggregator.background_sync import BackgroundSync

    stale = datetime.now(UTC) - timedelta(seconds=2000)
    _SlowSource.active = _SlowSource.peak = 0
    github, notion = (
        _SlowSource("github", last_sync_at=stale),
        _SlowSource("notion", last_sync_at=stale),
    )
    svc, cache = await _make_service(
        tmp_path,
        {"github": github, "notion": notion},
        {"github_stale_secs": 600, "notion_stale_secs": 600},
    )
    try:
        await BackgroundSync(service=svc)._tick()
        assert (github.sync_calls, notion.sync_calls) == (1, 1)
        assert _SlowSource.peak == 2, "the two stale sources were synced one after the other"
    finally:
        await cache.close()


async def test_p1_automatic_syncs_requested_together_share_one_sync(tmp_path: Path) -> None:
    _SlowSource.active = _SlowSource.peak = 0
    github = _SlowSource("github", last_sync_at=datetime.now(UTC) - timedelta(seconds=2000))
    svc, cache = await _make_service(tmp_path, {"github": github}, {"github_stale_secs": 600})
    try:
        await asyncio.gather(*(svc._sync._on_access_sync("github") for _ in range(3)))
        assert github.sync_calls == 1, f"{github.sync_calls} syncs ran for three requests"
    finally:
        await cache.close()


async def test_p1_a_persons_sync_now_still_runs_its_own_sync(tmp_path: Path) -> None:
    _SlowSource.active = _SlowSource.peak = 0
    github = _SlowSource("github", last_sync_at=datetime.now(UTC) - timedelta(seconds=2000))
    svc, cache = await _make_service(tmp_path, {"github": github}, {"github_stale_secs": 600})
    try:
        await asyncio.gather(svc.sync_source("github"), svc.sync_source("github"))
        assert github.sync_calls == 2 and _SlowSource.peak == 1, "one after the other"
    finally:
        await cache.close()


async def _service_with_four_sources() -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local", "github", "notion", "azure"],
        cache=cache,
        settings=settings,
        credential_store=store,
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


async def _count_queries(svc: AggregatorService) -> int:
    statements = await _statements(svc, svc.list_sources)
    return len([s for s in statements if "COUNT(" in s.upper()])


async def test_p7_the_number_of_count_queries_does_not_grow_with_the_number_of_sources() -> None:
    single, many = await _build_aggregator(), await _service_with_four_sources()
    try:
        one = await _count_queries(single)
        four = await _count_queries(many)
    finally:
        await single.cache.close()
        await many.cache.close()
    assert four == one, f"{one} count queries for 1 source, {four} for 4"


async def test_p8_the_assigned_to_me_snapshot_reads_only_the_external_ids() -> None:
    svc = await _build_aggregator()
    statements = await _statements(svc, lambda: svc._sync._assigned_external_ids("local"))
    assert statements, "the snapshot reads the database"
    assert not any("SELECT *" in s.upper() or "body" in s for s in statements), statements[:1]


async def test_p3_the_briefing_does_not_load_whole_buckets_to_keep_a_few() -> None:
    svc = await _build_aggregator()
    past = datetime.now(UTC) - timedelta(days=3)
    for n in range(80):
        await svc.add_item(title=f"overdue {n}", is_task=True, due_at=past)
    loaded = 0
    original = svc.cache.find_item_rows

    async def counting(**kwargs):  # type: ignore[no-untyped-def]
        nonlocal loaded
        rows = await original(**kwargs)
        loaded += len(rows)
        return rows

    svc.cache.find_item_rows = counting  # type: ignore[method-assign]
    briefing = await agent_context(svc, limit=5)
    assert len(briefing.overdue) == 5
    assert briefing.counts.overdue == 80, "the full size is still reported"
    assert loaded <= 60, f"{loaded} rows loaded to build a briefing of at most 25 items"


async def _item_reads_for_links(link_count: int) -> int:
    svc = await _build_aggregator()
    hub = await svc.add_item(title="hub")
    for n in range(link_count):
        other = await svc.add_item(title=f"other {n}")
        await svc.link_items(from_item_id=str(hub.id), to_item_id=str(other.id))
    statements = await _statements(svc, lambda: svc.list_links(str(hub.id)))
    return len([s for s in statements if "FROM items" in s])


async def test_p9_listing_links_reads_the_other_items_in_one_query() -> None:
    assert await _item_reads_for_links(2) == await _item_reads_for_links(12)


async def _item_reads_for_completing(blocker_count: int) -> int:
    svc = await _build_aggregator()
    target = await svc.add_item(title="target", is_task=True)
    for n in range(blocker_count):
        blocker = await svc.add_item(title=f"blocker {n}", is_task=True)
        await svc.add_dependency(blocker_id=blocker.id, blocked_id=target.id)
        await svc.mark_done(blocker.id)
    statements = await _statements(svc, lambda: svc.mark_done(target.id))
    return len([s for s in statements if "FROM items" in s])


async def test_p9_completing_a_task_reads_its_blockers_in_one_query() -> None:
    assert await _item_reads_for_completing(2) == await _item_reads_for_completing(12)


async def _bulk_service(tasks: int, extra_tags: int = 0) -> AggregatorService:
    svc = await _build_aggregator()
    for n in range(extra_tags):
        await svc.add_item(title=f"tag holder {n}", tags=[f"tag-{n}"])
    for n in range(tasks):
        await svc.add_item(title=f"task {n}", is_task=True, tags=["a"])
    return svc


async def test_p2_a_bulk_operation_announces_itself_once() -> None:
    from notesmcp.core.models import ItemQuery

    svc = await _bulk_service(100)
    async with svc._events.subscribe() as queue:
        await svc.bulk_complete(query=ItemQuery(is_task=True, done=False))
        events = [queue.get_nowait() for _ in range(queue.qsize())]
    changed = [e for e in events if e["type"] == "item_changed"]
    assert len(changed) == 1 and changed[0]["count"] == 100, [e["type"] for e in events][:3]


async def test_p2_a_bulk_operation_does_not_read_the_whole_tags_table_for_every_item() -> None:
    from notesmcp.core.models import ItemQuery

    svc = await _bulk_service(10, extra_tags=40)
    statements = await _statements(
        svc, lambda: svc.bulk_complete(query=ItemQuery(is_task=True, done=False))
    )
    whole = [s for s in statements if "FROM tags ORDER BY" in s]
    assert len(whole) <= 1, f"{len(whole)} whole-table tag reads for 10 items"


async def _rows_loaded_by_set_parent(other_items: int) -> int:
    svc = await _build_aggregator()
    child = await svc.add_item(title="child")
    parent = await svc.add_item(title="parent")
    for n in range(other_items):
        await svc.add_item(title=f"filler {n}")
    loaded = 0
    original = svc.cache.list_relationship_rows

    async def counting():  # type: ignore[no-untyped-def]
        nonlocal loaded
        rows, edges = await original()
        loaded += len(rows)
        return rows, edges

    svc.cache.list_relationship_rows = counting  # type: ignore[method-assign]
    await svc.set_parent(child.id, parent.id)
    return loaded


async def test_p5_checking_a_parent_does_not_load_every_item() -> None:
    assert await _rows_loaded_by_set_parent(60) == 0


async def test_p5_a_parent_that_would_make_a_cycle_is_still_refused() -> None:
    from notesmcp.core.errors import ValidationError

    svc = await _build_aggregator()
    top = await svc.add_item(title="top")
    middle = await svc.add_item(title="middle")
    bottom = await svc.add_item(title="bottom")
    await svc.set_parent(middle.id, top.id)
    await svc.set_parent(bottom.id, middle.id)
    for child, parent in ((top, bottom), (top, top), (middle, bottom)):
        try:
            await svc.set_parent(child.id, parent.id)
        except ValidationError:
            continue
        raise AssertionError(f"{child.title} under {parent.title} should be refused")


async def _snapshot(svc: AggregatorService) -> object:
    return await svc._views.relationship_snapshot()


async def test_p4_the_graph_is_not_rebuilt_after_writes_it_does_not_depend_on() -> None:
    from notesmcp.security import api_keys as ak

    svc = await _build_aggregator()
    item = await svc.add_item(title="planned", is_task=True)
    before = await _snapshot(svc)
    await svc.cache.set_plan(str(item.id), "2026-12-01")
    await ak.mint(svc.cache, label="phone", scope="write")
    assert await _snapshot(svc) is before, "an unrelated write rebuilt the graph"


async def test_p4_the_graph_is_rebuilt_after_every_write_it_does_depend_on() -> None:
    svc = await _build_aggregator()
    parent = await svc.add_item(title="parent", is_task=True)
    child = await svc.add_item(title="child", is_task=True)
    other = await svc.add_item(title="other", is_task=True)
    steps = {
        "a new item": lambda: svc.add_item(title="another", is_task=True),
        "a title edit": lambda: svc.update_item(child.id, title="renamed"),
        "completing": lambda: svc.mark_done(other.id),
        "a parent": lambda: svc.set_parent(child.id, parent.id),
        "a dependency": lambda: svc.add_dependency(parent.id, other.id),
        "archiving": lambda: svc.archive_item(other.id),
    }
    for label, step in steps.items():
        before = await _snapshot(svc)
        await step()
        assert await _snapshot(svc) is not before, f"{label} did not rebuild the graph"


async def test_p9_purging_many_items_announces_once_and_keeps_every_change_row() -> None:
    from notesmcp.aggregator.archive_purge import purge_expired

    svc = await _build_aggregator()
    ids = []
    for n in range(100):
        item = await svc.add_item(title=f"old {n}")
        await svc.archive_item(item.id)
        ids.append(str(item.id))
    async with svc._events.subscribe() as queue:
        purged = await purge_expired(svc, now=datetime.now(UTC) + timedelta(days=200))
        events = [queue.get_nowait() for _ in range(queue.qsize())]
    assert purged == 100
    changed = [e for e in events if e["type"] == "item_changed"]
    assert len(changed) == 1 and changed[0]["count"] == 100
    conn = svc.cache._require_conn()
    async with conn.execute("SELECT COUNT(*) FROM item_changes WHERE op = 'purge_item'") as cur:
        assert (await cur.fetchone())[0] == 100, "each purge is still in the change history"
