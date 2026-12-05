"""Repeating tasks: a held reopen changes nothing, and concurrent completions make one follow-up."""

from __future__ import annotations

import asyncio

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import HOLD_DELETES
from notesmcp.core.errors import HeldByRuleError
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import recurrence
from tests.web.conftest import _build_aggregator

AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")


@pytest.fixture
async def agg() -> AggregatorService:
    return await _build_aggregator()


async def _open_titled(agg: AggregatorService, title: str) -> list[dict[str, object]]:
    rows = await agg.cache.find_item_rows(is_task=True, done=False, limit=50)
    return [r for r in rows if r["title"] == title]


async def test_a_reopen_held_by_the_delete_rule_changes_nothing(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Backup", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "weekly")
    await agg.mark_done(task.id)
    await agg.cache.set_agent_rule(HOLD_DELETES, True)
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
    await agg.cache.set_agent_rule(HOLD_DELETES, True)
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
