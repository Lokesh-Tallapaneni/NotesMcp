"""The Projects list and a project's page give each project one health (C-B5)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import project_updates, projects, tasks
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _health_both_ways(agg: AggregatorService, project_id: str) -> tuple[str, str]:
    listed = (await tasks.tasks_by_project(agg))["health"].get(project_id, "on_track")
    page = (await projects.project_view(agg, project_id))["health"]
    return listed, page


async def test_a_posted_health_wins_on_the_list_as_on_the_page(agg: AggregatorService) -> None:
    project = await agg.create_project("Launch")
    late = agg.local_day.now() - timedelta(days=3)
    await agg.add_item(title="late", is_task=True, project_id=project.id, due_at=late)
    await project_updates.post_update(
        agg, str(project.id), body="Going well", health="at_risk", author="me"
    )
    assert await _health_both_ways(agg, str(project.id)) == ("at_risk", "at_risk")


@pytest.mark.parametrize(
    ("days_late", "on_time", "expected"),
    [
        ([1], 0, "at_risk"),
        ([60], 0, "at_risk"),
        ([1, 1], 7, "at_risk"),
        ([1, 1], 6, "off_track"),
        ([1, 7], 20, "at_risk"),
        ([1, 8], 20, "off_track"),
        ([], 3, "on_track"),
    ],
    ids=[
        "one late",
        "one very late",
        "two late of nine",
        "two late of eight",
        "two late, a week at most",
        "two late, one over a week",
        "none late",
    ],
)
async def test_health_grades_how_much_is_overdue_and_for_how_long(
    agg: AggregatorService, days_late: list[int], on_time: int, expected: str
) -> None:
    project = await agg.create_project("Launch")
    now = agg.local_day.now()
    for days in days_late:
        await agg.add_item(
            title="late", is_task=True, project_id=project.id, due_at=now - timedelta(days=days)
        )
    for _ in range(on_time):
        await agg.add_item(title="open", is_task=True, project_id=project.id)
    assert await _health_both_ways(agg, str(project.id)) == (expected, expected)


async def test_a_project_with_no_open_work_keeps_its_posted_health(agg: AggregatorService) -> None:
    project = await agg.create_project("Quiet")
    await project_updates.post_update(
        agg, str(project.id), body="Stuck", health="off_track", author="me"
    )
    assert await _health_both_ways(agg, str(project.id)) == ("off_track", "off_track")


async def test_the_page_reads_a_health_posted_before_twenty_later_updates(
    agg: AggregatorService,
) -> None:
    project = await agg.create_project("Chatty")
    pid = str(project.id)
    await project_updates.post_update(agg, pid, body="Risky", health="at_risk", author="me")
    for n in range(21):
        await project_updates.post_update(agg, pid, body=f"note {n}", health=None, author="me")
    assert await _health_both_ways(agg, pid) == ("at_risk", "at_risk")


async def test_the_page_grades_lateness_past_the_rows_it_shows(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projects, "TASK_ROW_CAP", 2)
    project = await agg.create_project("Launch")
    now = agg.local_day.now()
    for days in (1, 8):
        await agg.add_item(
            title="late", is_task=True, project_id=project.id, due_at=now - timedelta(days=days)
        )
    for _ in range(12):
        await agg.add_item(title="open", is_task=True, project_id=project.id)
    assert await _health_both_ways(agg, str(project.id)) == ("off_track", "off_track")


async def test_the_longest_overdue_task_is_found_by_instant_not_by_text(
    agg: AggregatorService,
) -> None:
    project = await agg.create_project("Launch")
    midnight = agg.local_day.start_of(agg.local_day.today())
    week_ago = midnight - timedelta(days=7)
    # An hour apart, with offsets that sort their text the other way round.
    ahead, behind = timezone(timedelta(hours=9)), timezone(timedelta(hours=-9))
    dues: list[datetime] = [
        (week_ago - timedelta(minutes=30)).astimezone(ahead),
        (week_ago + timedelta(minutes=30)).astimezone(behind),
    ]
    assert dues[0].isoformat() > dues[1].isoformat()
    for due in dues:
        await agg.add_item(title="late", is_task=True, project_id=project.id, due_at=due)
    for _ in range(12):
        await agg.add_item(title="open", is_task=True, project_id=project.id)
    assert await _health_both_ways(agg, str(project.id)) == ("off_track", "off_track")
