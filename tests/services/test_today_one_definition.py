"""The Today page and the today API read the same buckets; project totals are per project."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import plans, today
from notesmcp.services._shared import PATH_SEPARATOR
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _seed(agg: AggregatorService) -> None:
    day = agg.local_day
    start = day.start_of(day.today())
    add = agg.add_item
    late = await add(title="Late", is_task=True, due_at=start - timedelta(days=3))
    blocker = await add(title="Blocker", is_task=True, due_at=start - timedelta(days=1))
    await agg.add_dependency(blocker.id, late.id)
    await add(title="Due now", is_task=True, due_at=start + timedelta(hours=10))
    await add(title="Tomorrow", is_task=True, due_at=start + timedelta(days=1, hours=2))
    done = await add(title="Done late", is_task=True, due_at=start - timedelta(days=2))
    await agg.mark_done(done.id)
    snoozed = await add(title="Asleep", is_task=True, due_at=start - timedelta(days=1))
    await agg.snooze(snoozed.id, until=start + timedelta(days=3))
    planned = await add(title="Planned", is_task=True)
    await plans.set_plan(agg, str(planned.id), "today")
    slipped = await add(title="Slipped plan", is_task=True)
    await agg.cache.set_plan(str(slipped.id), (day.today() - timedelta(days=2)).isoformat())
    both = await add(title="Planned and due", is_task=True, due_at=start + timedelta(hours=3))
    await plans.set_plan(agg, str(both.id), "today")
    # A note can still carry a date (set later, or synced from a source); no task list shows it.
    note = await add(title="A note", is_task=False)
    await agg.set_due(note.id, start - timedelta(days=1))


async def test_the_page_and_the_api_list_the_same_tasks(agg: AggregatorService) -> None:
    await _seed(agg)
    view = await today.today_view(agg)
    buckets = await agg.today()
    assert [r["id"] for r in view["act_now"]] == [
        str(i.id) for i in (*buckets.overdue, *buckets.due_today)
    ]
    assert {r["id"] for r in view["planned"] + view["planned_evening"]} == {
        str(i.id) for i in buckets.planned_today
    }
    assert view["overdue_total"] == len(buckets.overdue)
    assert view["week"]["overdue"] == len(buckets.overdue)


async def test_same_named_projects_under_different_parents_are_counted_apart(
    agg: AggregatorService,
) -> None:
    data = await agg.create_project("Data")
    web = await agg.create_project("Web")
    for parent, open_tasks in ((data, 1), (web, 2)):
        api = await agg.create_project("API", parent_id=parent.id)
        for n in range(open_tasks):
            await agg.add_item(title=f"t{n}", is_task=True, project_id=api.id)
    rows = {r["project"]: r for r in (await today.today_view(agg))["by_project"]}
    assert rows[f"Data{PATH_SEPARATOR}API"]["open"] == 1
    assert rows[f"Web{PATH_SEPARATOR}API"]["open"] == 2
    assert "API" not in rows
