"""E2 (design E02): plan a task for a day, apart from its deadline."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services import plans, today
from tests.web.conftest import _build_aggregator

TODAY = date(2026, 11, 25)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("today", TODAY),
        ("Tomorrow", TODAY + timedelta(days=1)),
        ("2026-12-01", date(2026, 12, 1)),
        ("2026-11-25", TODAY),
    ],
)
def test_s01_days_are_read(text: str, expected: date) -> None:
    assert plans.resolve_day(text, TODAY) == expected


@pytest.mark.parametrize("text", ["yesterday", "2026-11-24", "soon", ""])
def test_s01_a_past_or_unreadable_day_is_refused(text: str) -> None:
    with pytest.raises(ValidationError) as err:
        plans.resolve_day(text, TODAY)
    assert err.value.field == "day"


async def test_s02_a_planned_task_shows_on_today_without_a_deadline(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Tidy desk", is_task=True)
    await plans.set_plan(agg, str(task.id), "today")
    view = await today.today_view(agg)
    assert [r["title"] for r in view["planned"]] == ["Tidy desk"]
    assert view["act_now"] == [] and view["planned_evening"] == []
    assert view["planned"][0]["status"] != "overdue"


async def test_s03_this_evening_is_its_own_group(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Call mum", is_task=True)
    await plans.set_plan(agg, str(task.id), "today", evening=True)
    view = await today.today_view(agg)
    assert [r["title"] for r in view["planned_evening"]] == ["Call mum"]
    assert view["planned"] == []


async def test_s04_a_plan_for_tomorrow_is_not_on_today(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Later", is_task=True)
    await plans.set_plan(agg, str(task.id), "tomorrow")
    view = await today.today_view(agg)
    assert view["planned"] == [] and view["planned_evening"] == []


async def test_s05_a_slipped_plan_rolls_over_quietly(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Slipped", is_task=True)
    yesterday = (agg.local_day.today() - timedelta(days=1)).isoformat()
    await agg.cache.set_plan(str(task.id), yesterday, evening=True)
    view = await today.today_view(agg)
    (row,) = view["planned"]
    assert row["title"] == "Slipped" and row["status"] != "overdue"
    assert view["planned_evening"] == []


async def test_s06_a_task_due_today_is_not_listed_twice(agg: AggregatorService) -> None:
    due = agg.local_day.start_of(agg.local_day.today()) + timedelta(hours=18)
    task = await agg.add_item(title="Due and planned", is_task=True, due_at=due)
    await plans.set_plan(agg, str(task.id), "today")
    view = await today.today_view(agg)
    assert [r["title"] for r in view["act_now"]] == ["Due and planned"]
    assert view["planned"] == []


async def test_s07_a_deadline_still_turns_red_when_planned(agg: AggregatorService) -> None:
    due = agg.local_day.start_of(agg.local_day.today()) - timedelta(days=2)
    task = await agg.add_item(title="Late", is_task=True, due_at=due)
    await plans.set_plan(agg, str(task.id), "today")
    view = await today.today_view(agg)
    assert view["act_now"][0]["status"] == "overdue"


async def test_s08_clearing_and_done_and_notes(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Plan then clear", is_task=True)
    await plans.set_plan(agg, str(task.id), "today")
    assert await plans.set_plan(agg, str(task.id), "none") == {"plan": None}
    assert await agg.cache.get_plans() == {}
    note = await agg.add_item(title="A note", is_task=False)
    with pytest.raises(ValidationError):
        await plans.set_plan(agg, str(note.id), "today")
    finished = await agg.add_item(title="Finished", is_task=True)
    await agg.mark_done(finished.id)
    with pytest.raises(ValidationError):
        await plans.set_plan(agg, str(finished.id), "today")
    done_view = await today.today_view(agg)
    assert done_view["planned"] == []
