"""Today's "Back from snooze" lists tasks that woke today, never one still asleep (D14)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.ids import ItemId
from notesmcp.services import today
from tests.services.test_local_day import _aggregator, _Clock

NOON = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


@pytest.fixture
async def clock() -> _Clock:
    return _Clock(NOON)


@pytest.fixture
async def agg(clock: _Clock) -> AsyncIterator[AggregatorService]:
    built = await _aggregator("UTC", clock)
    yield built
    await built.cache.close()


async def _back(agg: AggregatorService) -> dict[str, bool]:
    rows = (await today.today_view(agg))["back_from_snooze"]
    return {str(r["id"]): bool(r["done"]) for r in rows}


async def _snoozed(agg: AggregatorService, title: str, until: datetime) -> str:
    item = await agg.add_item(title=title, is_task=True)
    await agg.snooze(item.id, until)
    return str(item.id)


async def test_a_task_still_asleep_is_not_back_yet(agg: AggregatorService) -> None:
    item = await _snoozed(agg, "later today", NOON + timedelta(minutes=30))
    assert item not in await _back(agg)


async def test_it_is_back_once_its_snooze_ends(agg: AggregatorService, clock: _Clock) -> None:
    item = await _snoozed(agg, "later today", NOON + timedelta(minutes=30))
    clock.now = NOON + timedelta(minutes=31)
    assert (await _back(agg)).get(item) is False


async def test_a_woken_task_that_is_done_is_listed_as_done(
    agg: AggregatorService, clock: _Clock
) -> None:
    item = await _snoozed(agg, "woke and done", NOON + timedelta(minutes=5))
    clock.now = NOON + timedelta(minutes=10)
    await agg.mark_done(ItemId(item))
    assert (await _back(agg)).get(item) is True


async def test_today_reads_neither_done_tasks_nor_every_woken_one(
    agg: AggregatorService, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Today shows no done list and a few snooze returns: neither is read in full."""
    from notesmcp.cache.unified import NO_LIMIT

    for n in range(4):
        await _snoozed(agg, f"woke{n}", NOON + timedelta(minutes=n + 1))
    clock.now = NOON + timedelta(minutes=30)
    monkeypatch.setattr(today, "BACK_FROM_SNOOZE_SHOWN", 2)
    real = agg.cache.find_item_rows
    reads: list[dict[str, object]] = []

    async def spy(**filters: object) -> object:
        reads.append(filters)
        return await real(**filters)  # type: ignore[arg-type]

    monkeypatch.setattr(agg.cache, "find_item_rows", spy)
    got = await today.today_view(agg)
    assert not [r for r in reads if r.get("done") is True and r.get("done_after") is not None]
    snoozed = [r for r in reads if r.get("snoozed_between") is not None]
    assert snoozed and all(r["limit"] != NO_LIMIT for r in snoozed), snoozed
    assert len(got["back_from_snooze"]) == 2
