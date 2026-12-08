"""The legacy Inbox number counts in SQL and matches the row-by-row reading it replaced."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.services import nav
from notesmcp.services._shared import BACK_FROM_SNOOZE_SHOWN
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _reference(
    agg: AggregatorService, start: datetime, now: datetime, tomorrow: datetime
) -> int:
    act_now = await agg.cache.find_item_rows(
        is_task=True, done=False, due_before=tomorrow, limit=NO_LIMIT, projection="summary"
    )
    listed = {str(r["id"]) for r in act_now}
    woken = await agg.cache.find_item_rows(
        snoozed_between=(start, now),
        include_snoozed=True,
        limit=NO_LIMIT,
        projection="summary",
    )
    back = sum(1 for r in woken if str(r["id"]) not in listed)
    return (
        await agg.cache.count_unreviewed_changes()
        + len(act_now)
        + min(back, BACK_FROM_SNOOZE_SHOWN)
    )


async def _snoozed_until(agg: AggregatorService, item: str, when: datetime) -> None:
    await agg.cache._require_conn().execute(
        "UPDATE items SET snoozed_until = ? WHERE id = ?", (when.isoformat(), item)
    )


async def test_the_count_matches_the_row_by_row_reading(agg: AggregatorService) -> None:
    day = agg.local_day
    start, tomorrow = day.start_of(day.today()), day.start_of(day.today() + timedelta(days=1))
    now = day.now()
    earlier, later = start + (now - start) / 2, now + (tomorrow - now) / 2
    due_now = await agg.add_item(title="due", is_task=True, due_at=earlier)
    woke_and_due = await agg.add_item(title="both", is_task=True, due_at=earlier)
    await _snoozed_until(agg, str(woke_and_due.id), earlier)
    woke_note = await agg.add_item(title="note")
    await _snoozed_until(agg, str(woke_note.id), earlier)
    still_asleep = await agg.add_item(title="asleep", is_task=True, due_at=earlier)
    await _snoozed_until(agg, str(still_asleep.id), later)
    finished = await agg.add_item(title="done", is_task=True, due_at=earlier)
    await agg.mark_done(finished.id)
    assert due_now
    got = await nav._inbox_count(agg, start, tomorrow, 0)
    assert got == await _reference(agg, start, agg.local_day.now(), tomorrow)
    assert got == 3  # due, both, the note back from snooze; the task still asleep is not counted
