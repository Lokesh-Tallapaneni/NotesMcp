"""tasks/view narrowed to one Insights cell: project, tag, due week or status, no snoozed."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services import tasks as tasks_service
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _titles(agg: AggregatorService, **kw: object) -> list[str]:
    page = await tasks_service.tasks_view(agg, **kw)  # type: ignore[arg-type]
    return sorted(t["title"] for t in page["items"])


async def _seed(agg: AggregatorService) -> dict[str, str]:
    data, web = await agg.create_project("Data"), await agg.create_project("Web")
    one = await agg.create_project("API", data.id)
    two = await agg.create_project("API", web.id)
    now = agg.local_day.now()
    late = await agg.add_item(title="late", is_task=True, project_id=one.id)
    await agg.set_due(late.id, now - timedelta(days=3))
    blocker = await agg.add_item(title="blocker", is_task=True, project_id=two.id)
    waits = await agg.add_item(title="waits", is_task=True, project_id=two.id)
    await agg.add_dependency(blocker.id, waits.id)
    tagged = await agg.add_item(title="tagged", is_task=True, project_id=two.id)
    await agg.add_tags(tagged.id, ["urgent"])
    sleeps = await agg.add_item(title="sleeps", is_task=True, project_id=two.id)
    await agg.snooze(sleeps.id, now + timedelta(days=2))
    week = now + timedelta(days=14)
    later = await agg.add_item(title="later", is_task=True)
    await agg.set_due(later.id, week)
    iso = week.isocalendar()
    return {"one": str(one.id), "two": str(two.id), "week": f"{iso.year}-W{iso.week:02d}"}


async def test_a_project_id_keeps_that_project_only(agg: AggregatorService) -> None:
    ids = await _seed(agg)
    assert await _titles(agg, project_id=ids["one"]) == ["late"]
    assert await _titles(agg, project_id=ids["two"]) == ["blocker", "sleeps", "tagged", "waits"]


async def test_snoozed_tasks_can_be_left_out_as_insights_counts_them(
    agg: AggregatorService,
) -> None:
    ids = await _seed(agg)
    titles = await _titles(agg, project_id=ids["two"], include_snoozed=False)
    assert titles == ["blocker", "tagged", "waits"]


async def test_the_open_tab_leaves_out_overdue_and_waiting(agg: AggregatorService) -> None:
    ids = await _seed(agg)
    assert await _titles(agg, project_id=ids["two"], tab="open", include_snoozed=False) == [
        "blocker",
        "tagged",
    ]
    assert await _titles(agg, project_id=ids["one"], tab="open") == []


async def test_a_tag_and_a_due_week_narrow_the_list(agg: AggregatorService) -> None:
    ids = await _seed(agg)
    assert await _titles(agg, tag="URGENT") == ["tagged"]
    assert await _titles(agg, due_week=ids["week"]) == ["later"]
    assert "later" not in await _titles(agg, due_week="none")
    assert "blocker" in await _titles(agg, due_week="none")


@pytest.mark.parametrize("week", ["2026-51", "W51", "2026-W54", "next", "9999-W52"])
async def test_a_bad_due_week_is_refused(agg: AggregatorService, week: str) -> None:
    with pytest.raises(ValidationError):
        await tasks_service.tasks_view(agg, due_week=week)


async def test_a_tag_named_with_a_hash_is_not_the_tag_without_it(agg: AggregatorService) -> None:
    hashed = await agg.add_item(title="hashed", is_task=True)
    await agg.add_tags(hashed.id, ["#ops"])
    plain = await agg.add_item(title="plain", is_task=True)
    await agg.add_tags(plain.id, ["ops"])
    assert await _titles(agg, tag="#ops") == ["hashed"]
    assert await _titles(agg, tag="ops") == ["plain"]


async def test_an_unknown_project_id_is_an_empty_list(agg: AggregatorService) -> None:
    await _seed(agg)
    assert await _titles(agg, project_id="01NOPE") == []


async def test_a_due_week_and_the_due_today_tab_both_hold(agg: AggregatorService) -> None:
    ids = await _seed(agg)
    page = await tasks_service.tasks_view(agg, due_week=ids["week"], tab="today")
    assert page["items"] == [] and page["tab_counts"]["today"] == 0
    assert page["tab_counts"]["all"] == 1


async def test_the_done_tab_lists_only_finished_tasks(agg: AggregatorService) -> None:
    """The phone reads finished tasks on their own instead of every task again."""
    await agg.add_item(title="still open", is_task=True)
    finished = await agg.add_item(title="finished", is_task=True)
    await agg.mark_done(finished.id)
    await agg.add_item(title="a note")
    page = await tasks_service.tasks_view(agg, tab="done")
    assert [t["title"] for t in page["items"]] == ["finished"]
    assert page["total"] == 1
