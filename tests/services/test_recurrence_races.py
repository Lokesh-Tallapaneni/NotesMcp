"""Repeating tasks: a held reopen changes nothing, and concurrent completions make one follow-up."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import HOLD_DELETES
from notesmcp.core.errors import HeldByRuleError
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import recurrence
from tests.web.conftest import _build_aggregator

AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _open_titled(agg: AggregatorService, title: str) -> list[dict[str, object]]:
    rows = await agg.cache.find_item_rows(is_task=True, done=False, limit=50)
    return [r for r in rows if r["title"] == title]


async def test_a_reopen_held_by_the_delete_rule_changes_nothing(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Backup", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "weekly")
    await agg.mark_done(task.id)
    await agg.cache.agents.set_agent_rule(HOLD_DELETES, True)
    with acting_as(AGENT), pytest.raises(HeldByRuleError):
        await agg.mark_undone(task.id)
    assert bool((await agg.cache.get_item_row(str(task.id)))["done"]) is True
    assert await agg.cache.get_spawn(str(task.id)) is not None
    assert len(await _open_titled(agg, "Backup")) == 1


async def test_an_agent_may_reopen_a_repeating_task_whose_follow_up_is_already_done(
    agg: AggregatorService,
) -> None:
    task = await agg.add_item(title="Backup", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "weekly")
    await agg.mark_done(task.id)
    (follow_up,) = await _open_titled(agg, "Backup")
    await agg.mark_done(follow_up["id"])  # type: ignore[arg-type]
    await agg.cache.agents.set_agent_rule(HOLD_DELETES, True)
    with acting_as(AGENT):
        reopened = await agg.mark_undone(task.id)
    assert reopened.done is False


async def test_a_reopen_looks_up_the_follow_up_once_and_archives_the_one_it_checked(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = await agg.add_item(title="Backup", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "weekly")
    await agg.mark_done(task.id)
    (follow_up,) = await _open_titled(agg, "Backup")
    lookups: list[str] = []
    real_get_spawn = agg.cache.get_spawn

    async def counting_get_spawn(item_id: str) -> str | None:
        lookups.append(item_id)
        return await real_get_spawn(item_id)

    monkeypatch.setattr(agg.cache, "get_spawn", counting_get_spawn)
    await agg.mark_undone(task.id)
    assert lookups == [str(task.id)]
    assert bool((await agg.cache.get_item_row(str(follow_up["id"])))["archived"]) is True
    assert await real_get_spawn(str(task.id)) is None


async def test_concurrent_completions_create_one_follow_up(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Water plants", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "every 3 days")
    await asyncio.gather(*(agg.mark_done(task.id) for _ in range(5)))
    assert len(await _open_titled(agg, "Water plants")) == 1


async def test_a_slow_follow_up_does_not_hold_up_another_repeating_task(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    slow = await agg.add_item(title="Slow", is_task=True)
    quick = await agg.add_item(title="Quick", is_task=True)
    for task in (slow, quick):
        await recurrence.set_recurrence(agg, str(task.id), "weekly")
    entered, release = asyncio.Event(), asyncio.Event()
    follow_ups = agg._writes._follow_ups
    real_body_changed = follow_ups._body_changed

    async def held_body_changed(item_id: str, body: str, **kwargs: str) -> None:
        row = await agg.cache.get_item_row(item_id)
        if row is not None and row["title"] == "Slow":
            entered.set()
            await release.wait()
        await real_body_changed(item_id, body, **kwargs)

    monkeypatch.setattr(follow_ups, "_body_changed", held_body_changed)
    slow_done = asyncio.create_task(agg.mark_done(slow.id))
    await asyncio.wait_for(entered.wait(), 5)
    quick_done = asyncio.create_task(agg.mark_done(quick.id))
    finished, _ = await asyncio.wait({quick_done}, timeout=5)
    quick_follow_ups = await _open_titled(agg, "Quick")
    release.set()
    await asyncio.gather(slow_done, quick_done)
    assert quick_done in finished
    assert len(quick_follow_ups) == 1
    assert len(await _open_titled(agg, "Slow")) == 1


async def test_a_follow_up_that_fails_half_way_leaves_nothing_and_a_retry_makes_one(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = await agg.add_item(title="Backup", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "weekly")
    real_record_spawn = agg.cache.record_spawn

    async def failing_record_spawn(item_id: str, next_id: str) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(agg.cache, "record_spawn", failing_record_spawn)
    await agg.mark_done(task.id)
    assert await _open_titled(agg, "Backup") == []

    monkeypatch.setattr(agg.cache, "record_spawn", real_record_spawn)
    await agg.mark_done(task.id)
    (follow_up,) = await _open_titled(agg, "Backup")
    rules = await agg.cache.get_recurrences([str(task.id), str(follow_up["id"])])
    assert rules[str(follow_up["id"])] == rules[str(task.id)]
    assert await agg.cache.get_spawn(str(task.id)) == str(follow_up["id"])
