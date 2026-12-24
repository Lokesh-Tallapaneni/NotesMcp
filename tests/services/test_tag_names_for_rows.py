"""Task rows read their tags for those rows only, never the whole tags table (S2-04)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.services._shared import tag_names
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_tag_names_read_only_the_rows_tags(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    tagged = await agg.add_item(title="Pay rent", is_task=True)
    await agg.add_tags(tagged.id, ["home", "bills"])
    bare = await agg.add_item(title="Call Sam", is_task=True)

    async def whole_table() -> list[object]:
        raise AssertionError("read every tag in the database")

    monkeypatch.setattr(agg.cache, "list_tag_rows", whole_table)
    names = await tag_names(agg, [str(tagged.id), str(bare.id)])
    assert names == {str(tagged.id): ["bills", "home"], str(bare.id): []}


async def test_waiting_tasks_per_project_come_from_the_graph_rows(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Projects page re-read every blocked task's full row, body included, though the
    graph's rows already hold what a status needs (S2-05)."""
    from notesmcp.services.tasks import tasks_by_project

    project = await agg.create_project("Launch")
    blocker = await agg.add_item(title="Design", is_task=True, project_id=project.id)
    blocked = await agg.add_item(title="Build", is_task=True, project_id=project.id)
    await agg.add_dependency(blocker.id, blocked.id)

    async def full_rows(ids: object) -> list[object]:
        raise AssertionError("read the blocked tasks' full rows")

    monkeypatch.setattr(agg.cache, "get_item_rows_by_ids", full_rows)
    figures = await tasks_by_project(agg)
    assert figures["projects"][str(project.id)]["waiting"] == 1
