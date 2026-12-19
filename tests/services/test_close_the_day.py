"""E4 (design E04): the end-of-day summary."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import plans, today
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _at(agg: AggregatorService, days: int, hours: int = 12):
    return agg.local_day.start_of(agg.local_day.today() + timedelta(days=days)) + timedelta(
        hours=hours
    )


async def test_s01_the_day_splits_into_done_slipped_and_tomorrow(agg: AggregatorService) -> None:
    finished = await agg.add_item(title="Finished", is_task=True)
    await agg.mark_done(finished.id)
    await agg.add_item(title="Due today", is_task=True, due_at=_at(agg, 0, 18))
    await agg.add_item(title="Overdue", is_task=True, due_at=_at(agg, -3))
    planned = await agg.add_item(title="Planned today", is_task=True)
    await plans.set_plan(agg, str(planned.id), "today")
    await agg.add_item(title="Due tomorrow", is_task=True, due_at=_at(agg, 1, 9))
    later = await agg.add_item(title="Planned tomorrow", is_task=True)
    await plans.set_plan(agg, str(later.id), "tomorrow")
    await agg.add_item(title="Next week", is_task=True, due_at=_at(agg, 6))
    out = await today.close_the_day(agg)
    assert [r["title"] for r in out["done"]] == ["Finished"]
    assert {r["title"] for r in out["slipped"]} == {"Due today", "Overdue", "Planned today"}
    assert {r["title"] for r in out["tomorrow"]} == {"Due tomorrow", "Planned tomorrow"}


async def test_s02_only_plan_only_tasks_are_marked_movable(agg: AggregatorService) -> None:
    await agg.add_item(title="Deadline", is_task=True, due_at=_at(agg, 0, 17))
    planned = await agg.add_item(title="Just planned", is_task=True)
    await plans.set_plan(agg, str(planned.id), "today")
    out = await today.close_the_day(agg)
    by_title = {r["title"]: r["deadline"] for r in out["slipped"]}
    assert by_title == {"Deadline": True, "Just planned": False}


async def test_a_slipped_task_carries_the_plan_undo_puts_back(agg: AggregatorService) -> None:
    evening = await agg.add_item(title="Tonight", is_task=True)
    await plans.set_plan(agg, str(evening.id), "today", evening=True)
    await agg.add_item(title="Deadline only", is_task=True, due_at=_at(agg, 0, 17))
    out = await today.close_the_day(agg)
    by_title = {r["title"]: r["plan"] for r in out["slipped"]}
    today_iso = agg.local_day.today().isoformat()
    assert by_title == {"Tonight": {"day": today_iso, "evening": True}, "Deadline only": None}


async def test_s03_an_empty_day_is_empty_not_an_error(agg: AggregatorService) -> None:
    out = await today.close_the_day(agg)
    assert out["done"] == [] and out["slipped"] == [] and out["tomorrow"] == []
