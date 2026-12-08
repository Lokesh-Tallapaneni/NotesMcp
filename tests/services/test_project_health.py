"""The Projects list and a project's page give each project one health (C-B5)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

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


async def test_without_an_update_overdue_work_is_off_track_on_both(agg: AggregatorService) -> None:
    project = await agg.create_project("Launch")
    late = agg.local_day.now() - timedelta(days=3)
    await agg.add_item(title="late", is_task=True, project_id=project.id, due_at=late)
    assert await _health_both_ways(agg, str(project.id)) == ("off_track", "off_track")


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
