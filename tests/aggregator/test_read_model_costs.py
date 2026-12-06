"""Read models load only what they show (AGG-016)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import recurrence
from notesmcp.services.agent_context import agent_context
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _count_calls(monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> list[int]:
    calls: list[int] = []
    real = getattr(owner, name)

    async def counted(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        await asyncio.sleep(0)
        return await real(*args, **kwargs)

    monkeypatch.setattr(owner, name, counted)
    return calls


async def test_concurrent_callers_share_one_snapshot_rebuild(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await agg.add_item(title="One", is_task=True)
    loads = _count_calls(monkeypatch, agg.cache, "list_relationship_rows")
    snapshots = await asyncio.gather(*(agg.relationship_snapshot() for _ in range(5)))
    assert len(loads) == 1
    assert all(s is snapshots[0] for s in snapshots)


async def test_the_briefing_reads_only_the_recently_done_it_shows(
    agg: AggregatorService,
) -> None:
    for n in range(4):
        task = await agg.add_item(title=f"Done {n}", is_task=True)
        await agg.mark_done(task.id)
    buckets = await agg._views.today(done_limit=2)
    assert [i.title for i in buckets.recently_done] == ["Done 3", "Done 2"]
    assert len((await agent_context(agg, limit=1)).recently_done) == 1


@pytest.mark.parametrize("read", ["get_item", "duplicate_item", "spawn"])
async def test_one_items_tags_are_read_without_loading_every_tag(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    for n in range(5):
        await agg.add_item(title=f"Other {n}", tags=[f"other-{n}"])
    item = await agg.add_item(title="Mine", is_task=True, tags=["home", "bills"])
    if read == "spawn":
        await recurrence.set_recurrence(agg, str(item.id), "weekly")
    every_tag = _count_calls(monkeypatch, agg.cache, "list_tag_rows")
    if read == "get_item":
        view = await agg.get_item(item.id)
        assert view.tag_names == ("bills", "home")
    elif read == "duplicate_item":
        copy = await agg.duplicate_item(item.id)
        names = await agg.cache.get_tag_names_for_items([str(copy.id)])
        assert sorted(names[str(copy.id)]) == ["bills", "home"]
    else:
        await agg.mark_done(item.id)
        follow_up = await agg.cache.get_spawn(str(item.id))
        assert follow_up is not None
        names = await agg.cache.get_tag_names_for_items([follow_up])
        assert sorted(names[follow_up]) == ["bills", "home"]
    assert every_tag == []
