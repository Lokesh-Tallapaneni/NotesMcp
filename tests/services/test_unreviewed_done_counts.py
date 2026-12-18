"""D3 (design D03): counts that include an agent's unreviewed completions say so."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import today
from tests.web.conftest import _build_aggregator

AGENT = Actor(prefix="nmk_x", label="claude-laptop", scope="write")
LONG_AGO = datetime.now(UTC) - timedelta(days=60)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_s01_an_agent_completion_waiting_for_review_is_marked(agg: AggregatorService) -> None:
    mine = await agg.add_item(title="I did this", is_task=True)
    theirs = await agg.add_item(title="agent did this", is_task=True)
    await agg.mark_done(mine.id)
    with acting_as(AGENT):
        await agg.mark_done(theirs.id)
    week = (await today.today_view(agg))["week"]
    assert week["done"] == 2 and week["done_unreviewed"] == 1


async def test_s02_keeping_the_change_removes_the_mark(agg: AggregatorService) -> None:
    item = await agg.add_item(title="agent did this", is_task=True)
    with acting_as(AGENT):
        await agg.mark_done(item.id)
    assert (await today.today_view(agg))["week"]["done_unreviewed"] == 1
    await agg.cache.accept_unreviewed_changes(limit=10)
    week = (await today.today_view(agg))["week"]
    assert week["done"] == 1 and week["done_unreviewed"] == 0


async def test_s02_undoing_the_change_removes_the_mark_and_the_count(
    agg: AggregatorService,
) -> None:
    item = await agg.add_item(title="agent did this", is_task=True)
    with acting_as(AGENT):
        await agg.mark_done(item.id)
    (change,) = await agg.cache.list_changes(pending_review=True, limit=10)
    await agg.revert_change(int(change["id"]))
    week = (await today.today_view(agg))["week"]
    assert week["done"] == 0 and week["done_unreviewed"] == 0


async def test_s03_a_task_the_agent_reopened_is_not_counted(agg: AggregatorService) -> None:
    item = await agg.add_item(title="flip flop", is_task=True)
    with acting_as(AGENT):
        await agg.mark_done(item.id)
        await agg.mark_undone(item.id)
    assert (await today.today_view(agg))["week"]["done_unreviewed"] == 0


async def test_s04_the_stats_carry_the_same_number_for_insights(agg: AggregatorService) -> None:
    item = await agg.add_item(title="agent did this", is_task=True)
    with acting_as(AGENT):
        await agg.mark_done(item.id)
    assert (await agg.stats(days=14))["done_unreviewed"] == 1
    assert (await agg.stats(days=1))["done_unreviewed"] == 1


async def test_s04_a_completion_older_than_the_window_is_not_counted(
    agg: AggregatorService,
) -> None:
    item = await agg.add_item(title="old agent work", is_task=True)
    with acting_as(AGENT):
        await agg.mark_done(item.id)
    since_future = datetime.now(UTC) + timedelta(days=1)
    assert await agg.cache.count_unreviewed_completions(since_future) == 0
    assert await agg.cache.count_unreviewed_completions(LONG_AGO) == 1
