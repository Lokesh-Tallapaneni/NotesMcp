"""A purge logs its deletions in one write, however many items it removes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.archive_purge import purge_items
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AdapterError
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _archived(agg: AggregatorService, count: int) -> list[str]:
    ids = []
    for n in range(count):
        item = await agg.add_item(title=f"old {n}")
        await agg.archive_item(item.id)
        ids.append(str(item.id))
    return ids


async def _change_log_statements(agg: AggregatorService, ids: list[str]) -> int:
    """Statements that touch the change log while ``ids`` are purged."""
    db = agg.cache._db
    seen: list[str] = []
    real = {name: getattr(db, name) for name in ("execute", "executemany", "query")}

    def watch(name: str) -> Any:
        def call(sql: str, *args: Any, **kwargs: Any) -> Any:
            if "item_changes" in sql:
                seen.append(sql)
            return real[name](sql, *args, **kwargs)

        return call

    for name in real:
        setattr(db, name, watch(name))
    try:
        await purge_items(agg, ids)
    finally:
        for name, fn in real.items():
            setattr(db, name, fn)
    return len(seen)


async def test_purging_more_items_takes_no_more_change_log_writes(agg: AggregatorService) -> None:
    one = await _change_log_statements(agg, await _archived(agg, 1))
    five_ids = await _archived(agg, 5)
    async with agg.subscribe_events() as events:
        five = await _change_log_statements(agg, five_ids)
        published = [events.get_nowait() for _ in range(events.qsize())]
    assert five == one
    logged = await agg.cache.list_changes(limit=50)
    assert {c["item_id"] for c in logged if c["op"] == "purge_item"} >= set(five_ids)
    # One live event says how many went, as before.
    assert {"type": "item_changed", "op": "bulk", "count": 5}.items() <= published[-1].items()


async def test_a_purge_whose_log_entry_fails_deletes_nothing(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deletions, the dismissed review rows and the history rows land together, so a purge
    never removes items without leaving their history."""
    ids = await _archived(agg, 2)

    async def _log_fails(**_: Any) -> None:
        raise AdapterError(backend="sqlite", message="disk I/O error")

    monkeypatch.setattr(agg.cache, "record_changes", _log_fails)
    with pytest.raises(AdapterError):
        await purge_items(agg, ids)
    assert sorted(await agg.cache.list_archived_local_ids()) == sorted(ids)
