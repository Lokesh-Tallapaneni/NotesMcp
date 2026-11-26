"""tasks/view pages past the per-page cap with offset, limit, total and next_offset."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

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


async def _seed(agg: AggregatorService, n: int) -> None:
    start = datetime.now(UTC) + timedelta(days=1)
    for i in range(n):
        await agg.add_item(title=f"t{i:02d}", is_task=True, due_at=start + timedelta(hours=i))
    await agg.add_item(title="undated", is_task=True)


async def test_pages_cover_every_task_once_in_due_order(agg: AggregatorService) -> None:
    await _seed(agg, 9)
    seen: list[str] = []
    offset: int | None = 0
    while offset is not None:
        page = await tasks_service.tasks_view(agg, offset=offset, limit=4)
        assert page["total"] == 10
        seen += [t["title"] for t in page["tasks"]]
        offset = page["next_offset"]
        assert page["truncated"] is (offset is not None)
    # Same order as before paging: no due date first, then earliest due, then id.
    assert seen == ["undated"] + [f"t{i:02d}" for i in range(9)]


async def test_the_default_is_one_page_with_no_next(agg: AggregatorService) -> None:
    await _seed(agg, 3)
    page = await tasks_service.tasks_view(agg)
    assert len(page["tasks"]) == 4 and page["total"] == 4
    assert page["next_offset"] is None and page["truncated"] is False


async def test_tab_counts_ignore_the_page(agg: AggregatorService) -> None:
    await _seed(agg, 5)
    page = await tasks_service.tasks_view(agg, offset=4, limit=2)
    assert [t["title"] for t in page["tasks"]] == ["t03", "t04"]
    assert page["tab_counts"]["all"] == 6 and page["counts"]["all"] == 2


@pytest.mark.parametrize(("asked", "used"), [(5000, tasks_service.TASKS_PAGE_MAX), (1, 1)])
async def test_the_page_size_is_capped(agg: AggregatorService, asked: int, used: int) -> None:
    await _seed(agg, 2)
    page = await tasks_service.tasks_view(agg, limit=asked)
    assert len(page["tasks"]) == min(used, 3)


async def test_a_zero_limit_is_refused(agg: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await tasks_service.tasks_view(agg, limit=0)


async def test_an_offset_past_the_end_is_an_empty_last_page(agg: AggregatorService) -> None:
    await _seed(agg, 2)
    page = await tasks_service.tasks_view(agg, offset=50)
    assert page["tasks"] == [] and page["total"] == 3 and page["next_offset"] is None
