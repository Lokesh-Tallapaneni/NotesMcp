"""The review queue reads names and previews in batches, not once per change."""

from __future__ import annotations

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services.inbox import list_changes
from tests.aggregator.test_review_efficiency import _statements
from tests.web.conftest import _build_aggregator


async def _queue(agg: AggregatorService, n: int) -> None:
    for index in range(n):
        project = await agg.create_project(name=f"P{index}")
        item = await agg.add_item(title=f"t{index}", project_id=project.id)
        await agg.cache.record_item_change(
            item_id=str(item.id),
            op="add_item",
            actor_prefix="k",
            actor_label="agent",
            request_id=None,
            by_agent=True,
            diff={"project_id": [None, str(project.id)]},
        )


async def _count(n: int) -> int:
    agg = await _build_aggregator()
    try:
        await _queue(agg, n)
        page: dict[str, object] = {}

        async def read() -> None:
            page.update(await list_changes(agg, limit=100, review="pending"))

        seen = await _statements(agg, read)
        assert len(page["items"]) == n  # type: ignore[arg-type]
        return len(seen)
    finally:
        await agg.cache.close()


@pytest.mark.sqlite_only(
    reason="counts statements through SQLite's own connection; the SQL is the same on Postgres"
)
async def test_more_changes_do_not_mean_more_queries() -> None:
    assert await _count(2) == await _count(20)
