"""tasks/view pages past the per-page cap with limit, cursor, total and next_cursor."""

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


async def _walk(agg: AggregatorService, limit: int) -> list[str]:
    seen: list[str] = []
    cursor: str | None = None
    while True:
        page = await tasks_service.tasks_view(agg, limit=limit, cursor=cursor)
        seen += [t["title"] for t in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            return seen


async def test_pages_cover_every_task_once_in_due_order(agg: AggregatorService) -> None:
    await _seed(agg, 9)
    # Same order as before paging: no due date first, then earliest due, then id.
    assert await _walk(agg, 4) == ["undated"] + [f"t{i:02d}" for i in range(9)]


async def test_a_task_added_between_pages_does_not_repeat_a_row(agg: AggregatorService) -> None:
    await _seed(agg, 5)
    first = await tasks_service.tasks_view(agg, limit=3)
    await agg.add_item(title="also undated", is_task=True)
    rest = await tasks_service.tasks_view(agg, limit=10, cursor=first["next_cursor"])
    shown = [t["title"] for t in first["items"] + rest["items"]]
    assert len(shown) == len(set(shown)) and set(shown) >= {"undated", "t04"}


async def test_the_default_is_one_page_with_no_next(agg: AggregatorService) -> None:
    await _seed(agg, 3)
    page = await tasks_service.tasks_view(agg)
    assert len(page["items"]) == 4 and page["total"] == 4 and page["next_cursor"] is None


async def test_tab_counts_ignore_the_page(agg: AggregatorService) -> None:
    await _seed(agg, 5)
    first = await tasks_service.tasks_view(agg, limit=4)
    page = await tasks_service.tasks_view(agg, limit=2, cursor=first["next_cursor"])
    assert [t["title"] for t in page["items"]] == ["t03", "t04"]
    assert page["tab_counts"]["all"] == 6 and page["counts"]["all"] == 2


@pytest.mark.parametrize(("asked", "used"), [(5000, tasks_service.TASKS_PAGE_MAX), (1, 1)])
async def test_the_page_size_is_capped(agg: AggregatorService, asked: int, used: int) -> None:
    await _seed(agg, 2)
    page = await tasks_service.tasks_view(agg, limit=asked)
    assert len(page["items"]) == min(used, 3) and page["limit"] == used


async def test_a_zero_limit_is_refused(agg: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await tasks_service.tasks_view(agg, limit=0)


async def test_a_cursor_from_another_search_is_refused(agg: AggregatorService) -> None:
    await _seed(agg, 4)
    first = await tasks_service.tasks_view(agg, limit=2)
    with pytest.raises(ValidationError, match="other filters"):
        await tasks_service.tasks_view(agg, limit=2, cursor=first["next_cursor"], q="t0")
