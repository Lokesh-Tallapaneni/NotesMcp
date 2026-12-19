"""A project's page learns where it sits from its own view: no second read of every project."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import projects
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_the_view_names_the_parents_and_the_active_sub_projects(
    agg: AggregatorService,
) -> None:
    data = await agg.create_project("Data")
    api = await agg.create_project("API", parent_id=data.id)
    await agg.create_project("v2", parent_id=api.id)
    await agg.create_project("auth", parent_id=api.id)
    old = await agg.create_project("Legacy", parent_id=api.id)
    await agg.archive_project(old.id)
    place = (await projects.project_view(agg, str(api.id)))["project"]
    assert place["path"] == [{"id": str(data.id), "name": "Data"}]
    # Archived sub-projects stay off; the rest read in name order.
    assert [c["name"] for c in place["children"]] == ["auth", "v2"]
    top = (await projects.project_view(agg, str(data.id)))["project"]
    assert top["path"] == []
