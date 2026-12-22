"""Today's and the review's buckets are read side by side, not one after another."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.services import today as today_service
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _track(monkeypatch: pytest.MonkeyPatch, agg: AggregatorService, name: str) -> Callable[[], int]:
    """Wrap ``agg.<name>`` and answer how many of its calls were ever in flight at once."""
    real: Callable[..., Awaitable[Any]] = getattr(agg, name)
    active = peak = 0

    async def tracked(*args: Any, **kwargs: Any) -> Any:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            # Yield first, so buckets started together are all in flight before any returns.
            await asyncio.sleep(0.01)
            return await real(*args, **kwargs)
        finally:
            active -= 1

    monkeypatch.setattr(agg, name, tracked)
    return lambda: peak


async def test_todays_buckets_are_read_side_by_side(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await agg.add_item(title="due", is_task=True, due_at=agg.local_day.now() + timedelta(hours=1))
    peak = _track(monkeypatch, agg, "today_bucket")
    await today_service.today_buckets(agg, cap=10)
    assert peak() > 1


async def test_the_reviews_buckets_are_read_side_by_side(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await agg.add_item(title="new", is_task=True)
    peak = _track(monkeypatch, agg, "review_bucket")
    since = agg.local_day.now() - timedelta(days=7)
    await today_service.review_buckets(agg, since=since, cap=10)
    assert peak() > 1
