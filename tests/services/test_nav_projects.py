"""C1: the sidebar lists your projects, the busiest first, under the five main views."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import nav
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_projects_come_with_the_latest_activity_first_and_by_path(
    agg: AggregatorService,
) -> None:
    data = await agg.create_project("Data")
    api = await agg.create_project("API", parent_id=data.id)
    home = await agg.create_project("Home")
    await agg.add_item(title="old", is_task=True, project_id=home.id)
    await agg.add_item(title="new", is_task=True, project_id=api.id)
    listed = (await nav.nav_counts(agg))["projects"]
    assert [p["name"] for p in listed][:2] == ["Data › API", "Home"]  # noqa: RUF001
    assert {p["id"] for p in listed} == {data.id, api.id, home.id}


async def test_archived_projects_are_left_out_and_the_list_is_short(
    agg: AggregatorService,
) -> None:
    gone = await agg.create_project("Gone")
    await agg.create_project("Kept")
    await agg.archive_project(gone.id)
    # Checked while the list is short, so the length cap cannot be what hides it.
    short = (await nav.nav_counts(agg))["projects"]
    assert [p["name"] for p in short] == ["Kept"]
    for n in range(nav.NAV_PROJECTS + 3):
        await agg.create_project(f"P{n}")
    listed = (await nav.nav_counts(agg))["projects"]
    assert len(listed) == nav.NAV_PROJECTS
    assert "Gone" not in {p["name"] for p in listed}
