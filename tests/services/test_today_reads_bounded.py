"""Today and close-the-day read only the rows they list, and give the answers full reads gave."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.relationships import open_blockers
from notesmcp.services import plans, today
from notesmcp.services._shared import parse_time
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _at(agg: AggregatorService, days: int, hours: int = 12) -> datetime:
    day = agg.local_day
    return day.start_of(day.today() + timedelta(days=days)) + timedelta(hours=hours)


async def _workspace(agg: AggregatorService) -> None:
    home = await agg.create_project("Home")
    work = await agg.create_project("Work")
    blocker = await agg.add_item(title="Blocker", is_task=True, project_id=work.id)
    for n, (days, project) in enumerate(
        [(-5, home), (-1, work), (0, None), (1, home), (1, None), (3, work), (12, home)]
    ):
        item = await agg.add_item(
            title=f"t{n}", is_task=True, due_at=_at(agg, days), project_id=project and project.id
        )
        if n in (1, 5):
            await agg.add_dependency(blocker.id, item.id)
    for n in range(3):
        planned = await agg.add_item(title=f"plan{n}", is_task=True, project_id=home.id)
        await agg.cache.set_plan(
            str(planned.id), (agg.local_day.today() + timedelta(days=n - 1)).isoformat()
        )
    far = await agg.add_item(title="planned, due later", is_task=True, due_at=_at(agg, 9))
    await plans.set_plan(agg, str(far.id), "tomorrow")
    finished = await agg.add_item(title="planned, done", is_task=True)
    await plans.set_plan(agg, str(finished.id), "today")
    await agg.mark_done(finished.id)
    note = await agg.add_item(title="planned note")
    await agg.cache.set_plan(str(note.id), agg.local_day.today().isoformat())
    asleep = await agg.add_item(title="planned, snoozed", is_task=True)
    await plans.set_plan(agg, str(asleep.id), "today")
    await agg.snooze(asleep.id, _at(agg, 4))


async def _old_close(agg: AggregatorService) -> dict[str, Any]:
    day = agg.local_day
    t = day.today()
    tomorrow_start, after = day.start_of(t + timedelta(days=1)), day.start_of(t + timedelta(days=2))
    open_rows = await agg.cache.find_item_rows(
        is_task=True, done=False, limit=NO_LIMIT, projection="summary", order_by="due", order="asc"
    )
    plan = await agg.cache.get_plans(up_to=(t + timedelta(days=1)).isoformat())

    def due_in(r: dict[str, Any], lo: datetime, hi: datetime) -> bool:
        due = parse_time(r["due_at"])
        return due is not None and lo <= due < hi

    begin = datetime.min.replace(tzinfo=tomorrow_start.tzinfo)
    return {
        "slipped": [
            str(r["id"])
            for r in open_rows
            if due_in(r, begin, tomorrow_start)
            or (str(r["id"]) in plan and str(plan[str(r["id"])]["day"]) <= t.isoformat())
        ],
        "tomorrow": [
            str(r["id"])
            for r in open_rows
            if due_in(r, tomorrow_start, after)
            or plan.get(str(r["id"]), {}).get("day") == (t + timedelta(days=1)).isoformat()
        ],
    }


async def test_close_the_day_lists_what_a_full_read_listed(agg: AggregatorService) -> None:
    await _workspace(agg)
    got = await today.close_the_day(agg)
    want = await _old_close(agg)
    assert [r["id"] for r in got["slipped"]] == want["slipped"]
    assert [r["id"] for r in got["tomorrow"]] == want["tomorrow"]
    assert want["slipped"] and want["tomorrow"]


async def test_today_totals_match_a_full_read(agg: AggregatorService) -> None:
    await _workspace(agg)
    got = await today.today_view(agg)
    graph = await agg.relationship_graph()
    start = agg.local_day.start_of(agg.local_day.today())
    names = {str(p["id"]): str(p["name"]) for p in await agg.cache.list_project_rows()}
    rows = await agg.cache.find_item_rows(
        is_task=True, done=False, limit=NO_LIMIT, projection="summary"
    )
    want: dict[str, dict[str, int]] = defaultdict(lambda: {"open": 0, "overdue": 0, "waiting": 0})
    for r in rows:
        tally = want[names.get(str(r["project_id"]), "No project")]
        tally["open"] += 1
        due = parse_time(r["due_at"])
        if due is not None and due < start:
            tally["overdue"] += 1
        elif open_blockers(graph, str(r["id"])):
            tally["waiting"] += 1
    shown = {
        row["project"]: {k: row[k] for k in ("open", "overdue", "waiting")}
        for row in got["by_project"]
    }
    assert shown == dict(want)
    assert got["week"]["open"] == len(rows)
    assert got["overdue_total"] == sum(t["overdue"] for t in want.values()) == 2


async def test_only_the_shown_overdue_tasks_are_read(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(today, "ACT_NOW_OVERDUE_SHOWN", 2)
    for n in range(5):
        await agg.add_item(title=f"late{n}", is_task=True, due_at=_at(agg, -n - 1))
    got = await today.today_view(agg)
    assert (len(got["act_now"]), got["overdue_total"], got["overdue_hidden"]) == (2, 5, 3)


@pytest.mark.parametrize("view", [today.close_the_day, today.today_view])
async def test_no_unbounded_read_of_every_open_task(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch, view: Any
) -> None:
    await _workspace(agg)
    real = agg.cache.find_item_rows
    unbounded: list[dict[str, Any]] = []

    async def spy(**filters: Any) -> list[dict[str, Any]]:
        narrowed = {
            k
            for k in filters
            if k not in {"is_task", "done", "limit", "projection", "order_by", "order"}
        }
        # "Due before" alone still reaches every overdue task ever (S2-01); with a lower bound
        # it is one window of days.
        if "due_before" in narrowed and "due_after" not in narrowed:
            narrowed.discard("due_before")
        rows_read = filters.get("projection") not in {"count", "count_by_project"}
        if rows_read and filters.get("limit") == NO_LIMIT and not narrowed:
            unbounded.append(filters)
        return await real(**filters)

    monkeypatch.setattr(agg.cache, "find_item_rows", spy)
    await view(agg)
    assert unbounded == []


async def test_close_the_day_lists_a_bounded_slice_of_old_overdue_tasks(
    agg: AggregatorService,
) -> None:
    """Close the day read and returned every overdue task ever; it shows as many as Today does
    and says how many there are."""
    long_ago = agg.local_day.start_of(agg.local_day.today() - timedelta(days=30))
    for n in range(today.ACT_NOW_OVERDUE_SHOWN + 20):
        await agg.add_item(title=f"Old {n}", is_task=True, due_at=long_ago)
    closed = await today.close_the_day(agg)
    assert len(closed["slipped"]) == today.ACT_NOW_OVERDUE_SHOWN
    assert closed["slipped_total"] >= today.ACT_NOW_OVERDUE_SHOWN + 20


async def test_a_planned_overdue_task_past_the_slice_is_counted_once(
    agg: AggregatorService,
) -> None:
    """A task both overdue and planned for today, beyond the overdue slice, came back through
    the planned path: listed past the cap and counted twice in slipped_total."""
    day = agg.local_day
    shown = today.ACT_NOW_OVERDUE_SHOWN
    for n in range(shown):
        due = day.start_of(day.today() - timedelta(days=1))
        await agg.add_item(title=f"Recent {n}", is_task=True, due_at=due)
    oldest = await agg.add_item(
        title="Oldest", is_task=True, due_at=day.start_of(day.today() - timedelta(days=90))
    )
    await agg.cache.set_plan(str(oldest.id), day.today().isoformat())
    planned_only = await agg.add_item(title="Planned only", is_task=True)
    await agg.cache.set_plan(str(planned_only.id), day.today().isoformat())
    closed = await today.close_the_day(agg)
    ids = [s["id"] for s in closed["slipped"]]
    assert str(oldest.id) not in ids
    assert str(planned_only.id) in ids
    assert len(ids) == shown + 1
    assert closed["slipped_total"] == shown + 2


async def test_an_old_overdue_task_planned_for_tomorrow_is_still_set_for_tomorrow(
    agg: AggregatorService,
) -> None:
    """Keeping it out of slipped also dropped it from tomorrow (code review of #241)."""
    day = agg.local_day
    for n in range(today.ACT_NOW_OVERDUE_SHOWN):
        due = day.start_of(day.today() - timedelta(days=1))
        await agg.add_item(title=f"Recent {n}", is_task=True, due_at=due)
    oldest = await agg.add_item(
        title="Oldest", is_task=True, due_at=day.start_of(day.today() - timedelta(days=90))
    )
    await agg.cache.set_plan(str(oldest.id), (day.today() + timedelta(days=1)).isoformat())
    closed = await today.close_the_day(agg)
    assert str(oldest.id) in [t["id"] for t in closed["tomorrow"]]
    assert str(oldest.id) not in [s["id"] for s in closed["slipped"]]
