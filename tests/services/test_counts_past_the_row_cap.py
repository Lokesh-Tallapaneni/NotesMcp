"""Project figures and "accept all" cover every row, not just the first page."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import inbox, projects
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_project_counts_hold_past_the_row_cap(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projects, "TASK_ROW_CAP", 3)
    project = await agg.create_project("Big")
    for n in range(5):
        await agg.add_item(title=f"t{n}", is_task=True, project_id=project.id)
    done = await agg.add_item(title="done", is_task=True, project_id=project.id)
    await agg.mark_done(done.id)
    counts = (await projects.project_view(agg, str(project.id)))["counts"]
    assert (counts["total"], counts["done"]) == (6, 1)


async def test_accept_all_clears_more_than_one_batch(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inbox, "MAX_REVIEW_ROWS", 2)
    for n in range(5):
        await agg.cache.record_item_change(
            item_id=f"i{n}",
            op="update_item",
            actor_prefix="k",
            actor_label="agent",
            request_id=None,
            by_agent=True,
            diff={"title": ["a", "b"]},
        )
    assert await inbox.accept_all(agg) == 5
    assert await agg.cache.count_unreviewed_changes() == 0
