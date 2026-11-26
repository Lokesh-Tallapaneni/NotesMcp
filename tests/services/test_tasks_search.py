"""tasks/view?q= searches every task on the server, with paging and tab counts that follow it."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator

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


async def _titles(agg: AggregatorService, q: str, **kw: object) -> list[str]:
    page = await tasks_service.tasks_view(agg, q=q, **kw)  # type: ignore[arg-type]
    return sorted(t["title"] for t in page["tasks"])


async def _seed(agg: AggregatorService) -> None:
    pay = await agg.create_project("Payments")
    await agg.add_item(title="Retry the export", is_task=True)
    await agg.add_item(title="Call bank", is_task=True, project_id=pay.id)
    tagged = await agg.add_item(title="Write notes", is_task=True)
    await agg.add_tags(tagged.id, ["urgent"])
    sam = await agg.add_item(title="Plan sprint", is_task=True)
    await agg.set_assignee(sam.id, "Sam Lee")
    await agg.add_item(title="50% done_ish", is_task=True)
    await agg.add_item(title="a note about export", is_task=False)


@pytest.mark.parametrize(
    ("q", "titles"),
    [
        ("EXPORT", ["Retry the export"]),
        ("payments", ["Call bank"]),
        ("#urg", ["Write notes"]),
        ("sam", ["Plan sprint"]),
        ("50%", ["50% done_ish"]),
        ("b_n", []),  # "_" is literal: as a wildcard it would match "bank"
        ("done_i", ["50% done_ish"]),
    ],
)
async def test_the_search_covers_title_tags_project_and_assignee(
    agg: AggregatorService, q: str, titles: list[str]
) -> None:
    await _seed(agg)
    assert await _titles(agg, q) == titles


async def test_search_pages_and_counts_only_the_matches(agg: AggregatorService) -> None:
    for i in range(5):
        await agg.add_item(title=f"Match {i}", is_task=True)
    await agg.add_item(title="Other", is_task=True)
    page = await tasks_service.tasks_view(agg, q="match", limit=2)
    assert page["total"] == 5 and page["next_offset"] == 2
    assert page["tab_counts"]["all"] == 5 and page["tab_counts"]["nodue"] == 5


async def test_an_overlong_search_is_refused(agg: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await tasks_service.tasks_view(agg, q="x" * 201)


async def test_search_stays_fast_over_thousands_of_tasks(agg: AggregatorService) -> None:
    for i in range(3000):
        await agg.cache.upsert_item(
            id=f"t{i:05d}",
            source="local",
            external_id=None,
            external_url=None,
            title=f"Task number {i}",
            body="x" * 2000,
            is_task=True,
            done=False,
            done_at=None,
            due_at=None,
            snoozed_until=None,
            project_id=None,
            assigned_to_me=False,
            archived=False,
            created_at=None,
            updated_at=None,
            raw_payload=None,
        )
    times = []
    for _ in range(5):
        start = time.perf_counter()
        page = await tasks_service.tasks_view(agg, q="number 29")
        times.append(time.perf_counter() - start)
    assert page["total"] == 111
    assert sorted(times)[2] < 0.5  # p50 budget for 3,000 tasks (about 60 ms here)
