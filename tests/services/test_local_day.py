"""Read models decide "today", overdue and week starts in the configured time zone.

Pinned instants: 2026-11-13T20:00Z is 01:30 on Saturday 14 Nov in India (IST, UTC+5:30) but still
the 13th in UTC; 2026-11-13T17:00Z is 22:30 on the 13th in India.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.credentials.store import CredentialStore
from notesmcp.services import nav, tasks, today
from notesmcp.services.agent_context import agent_context

AFTER_IST_MIDNIGHT = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)
BEFORE_IST_MIDNIGHT = datetime(2026, 11, 13, 17, 0, tzinfo=UTC)


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


async def _aggregator(zone: str, clock: Callable[[], datetime]) -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings(timezone=zone)
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store, clock=clock
    )


@pytest.fixture
async def make() -> AsyncIterator[Callable[[str, datetime], Any]]:
    built: list[AggregatorService] = []

    async def _make(zone: str, now: datetime) -> AggregatorService:
        agg = await _aggregator(zone, _Clock(now))
        built.append(agg)
        return agg

    yield _make
    for agg in built:
        await agg.cache.close()


async def _task(agg: AggregatorService, title: str, due: str) -> ItemId:
    item = await agg.add_item(title=title, is_task=True)
    await agg.set_due(item.id, parse_when(due, day=agg.local_day))
    return item.id


async def _three_plain_dates(agg: AggregatorService) -> None:
    for day in ("13", "14", "15"):
        await _task(agg, f"due{day}", f"2026-11-{day}")


def _titles(rows: list[dict[str, Any]]) -> list[str]:
    return sorted(str(r["title"]) for r in rows)


# ---------------------------------------------------------------- Today view


async def test_after_local_midnight_today_is_the_14th(make: Any) -> None:
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    await _three_plain_dates(agg)
    view = await today.today_view(agg)
    assert view["date"] == "2026-11-14"
    assert _titles(view["act_now"]) == ["due13", "due14"]
    assert _titles(view["rest_of_week"]) == ["due15"]
    statuses = {r["title"]: (r["status"], r["days_overdue"]) for r in view["act_now"]}
    assert statuses == {"due13": ("overdue", 1), "due14": ("open", 0)}


async def test_before_local_midnight_today_is_still_the_13th(make: Any) -> None:
    agg = await make("Asia/Kolkata", BEFORE_IST_MIDNIGHT)
    await _three_plain_dates(agg)
    view = await today.today_view(agg)
    assert view["date"] == "2026-11-13"
    assert _titles(view["act_now"]) == ["due13"]
    assert [r["status"] for r in view["act_now"]] == ["open"]
    assert _titles(view["rest_of_week"]) == ["due14", "due15"]


async def test_utc_default_keeps_the_utc_day(make: Any) -> None:
    agg = await make("UTC", AFTER_IST_MIDNIGHT)
    await _three_plain_dates(agg)
    view = await today.today_view(agg)
    assert view["date"] == "2026-11-13"
    assert _titles(view["act_now"]) == ["due13"]
    assert _titles(view["rest_of_week"]) == ["due14", "due15"]


async def test_a_plain_date_is_stored_as_local_midnight(make: Any) -> None:
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    item_id = await _task(agg, "plain", "2026-11-14")
    row = await agg.cache.get_item_row(str(item_id))
    assert row is not None and row["due_at"] == "2026-11-14T00:00:00+05:30"


# ---------------------------------------------------------------- nav, tasks, briefing


@pytest.mark.parametrize(("now", "due_today"), [(AFTER_IST_MIDNIGHT, 2), (BEFORE_IST_MIDNIGHT, 1)])
async def test_nav_today_badge_counts_local_due_and_overdue(
    make: Any, now: datetime, due_today: int
) -> None:
    agg = await make("Asia/Kolkata", now)
    await _three_plain_dates(agg)
    counts = await nav.nav_counts(agg)
    assert counts["today"] == due_today
    assert counts["timezone"] == "Asia/Kolkata"


async def test_nav_reports_utc_by_default(make: Any) -> None:
    agg = await make("UTC", AFTER_IST_MIDNIGHT)
    assert (await nav.nav_counts(agg))["timezone"] == "UTC"


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (AFTER_IST_MIDNIGHT, {"due_today": 1, "overdue": 1}),
        (BEFORE_IST_MIDNIGHT, {"due_today": 1, "overdue": 0}),
    ],
)
async def test_tasks_view_counts_use_local_days(
    make: Any, now: datetime, expected: dict[str, int]
) -> None:
    agg = await make("Asia/Kolkata", now)
    await _three_plain_dates(agg)
    counts = (await tasks.tasks_view(agg))["counts"]
    assert {k: counts.get(k, 0) for k in expected} == expected


async def test_tasks_view_now_stays_utc(make: Any) -> None:
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    assert (await tasks.tasks_view(agg))["now"] == "2026-11-13T20:00:00+00:00"


async def test_days_overdue_counts_local_days(make: Any) -> None:
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    late = await _task(agg, "late", "2026-11-10")
    status = (await tasks.task_statuses(agg, [str(late)]))[str(late)]
    assert status["status"] == "overdue" and status["days_overdue"] == 4


async def test_agent_briefing_buckets_follow_the_zone(make: Any) -> None:
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    await _three_plain_dates(agg)
    briefing = await agent_context(agg)
    assert [i.title for i in briefing.overdue] == ["due13"]
    assert [i.title for i in briefing.due_today] == ["due14"]


async def test_search_due_today_token_uses_the_local_day(make: Any) -> None:
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    await _three_plain_dates(agg)
    assert [i.title for i in await agg.search("due:today")] == ["due14"]


async def test_summary_status_uses_the_local_day(make: Any) -> None:
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    await _three_plain_dates(agg)
    rows = {r["group"][0]: r["count"] for r in await agg.summarize(["status"])}
    assert rows == {"overdue": 1, "open": 2}


async def test_summary_weeks_are_local_weeks(make: Any) -> None:
    # 00:30 on Monday 16 Nov in India is 19:00 on Sunday 15 Nov in UTC.
    agg = await make("Asia/Kolkata", AFTER_IST_MIDNIGHT)
    await _task(agg, "monday", "2026-11-16T00:30:00+05:30")
    rows = await agg.summarize(["due_week"])
    assert [r["group"][0] for r in rows] == ["2026-W47"]
    utc = await make("UTC", AFTER_IST_MIDNIGHT)
    await _task(utc, "monday", "2026-11-16T00:30:00+05:30")
    assert [r["group"][0] for r in await utc.summarize(["due_week"])] == ["2026-W46"]


# ---------------------------------------------------------------- mixed offsets


async def test_a_due_time_sent_with_another_offset_is_compared_as_an_instant(make: Any) -> None:
    # 02:00 on the 14th at +05:30 is 20:30 on the 13th UTC: due today in UTC. Comparing the text
    # "2026-11-14T02:00..." with the UTC boundary "2026-11-14T00:00..." used to drop it.
    agg = await make("UTC", datetime(2026, 11, 13, 21, 0, tzinfo=UTC))
    await _task(agg, "offset", "2026-11-14T02:00:00+05:30")
    buckets = await agg.today()
    assert [i.title for i in buckets.due_today] == ["offset"]
    assert (await nav.nav_counts(agg))["today"] == 1


# ---------------------------------------------------------------- weeks and per-day counts


async def test_the_week_starts_at_local_monday_midnight(make: Any) -> None:
    clock = _Clock(datetime(2026, 11, 15, 18, 0, tzinfo=UTC))  # Sun 23:30 IST
    agg = await _aggregator("Asia/Kolkata", clock)
    try:
        sunday = await agg.add_item(title="sunday", is_task=True)
        await agg.mark_done(sunday.id)
        clock.now = datetime(2026, 11, 15, 18, 45, tzinfo=UTC)  # Mon 00:15 IST
        monday = await agg.add_item(title="monday", is_task=True)
        await agg.mark_done(monday.id)
        clock.now = datetime(2026, 11, 15, 19, 0, tzinfo=UTC)
        view = await today.today_view(agg)
        assert (view["week"]["done"], view["week"]["done_last_week"]) == (1, 1)
        assert view["done_per_day"] == {"2026-11-15": 1, "2026-11-16": 1}
    finally:
        await agg.cache.close()


async def test_in_utc_both_land_in_the_same_week_and_day(make: Any) -> None:
    clock = _Clock(datetime(2026, 11, 15, 18, 0, tzinfo=UTC))
    agg = await _aggregator("UTC", clock)
    try:
        for minute, title in ((0, "a"), (45, "b")):
            clock.now = datetime(2026, 11, 15, 18, minute, tzinfo=UTC)
            item = await agg.add_item(title=title, is_task=True)
            await agg.mark_done(item.id)
        clock.now = datetime(2026, 11, 15, 19, 0, tzinfo=UTC)
        view = await today.today_view(agg)
        assert view["week"]["done"] == 2
        assert view["done_per_day"] == {"2026-11-15": 2}
    finally:
        await agg.cache.close()


async def test_daily_counts_span_a_25_hour_dst_day(make: Any) -> None:
    # New York falls back on Sunday 1 Nov 2026: that day runs 04:00Z to 05:00Z next day.
    clock = _Clock(datetime(2026, 11, 1, 3, 30, tzinfo=UTC))
    agg = await _aggregator("America/New_York", clock)
    try:
        for created in (
            datetime(2026, 11, 1, 3, 30, tzinfo=UTC),  # Sat 31 Oct 23:30 EDT
            datetime(2026, 11, 1, 4, 30, tzinfo=UTC),  # Sun 1 Nov 00:30 EDT
            datetime(2026, 11, 2, 4, 30, tzinfo=UTC),  # Sun 1 Nov 23:30 EST
            datetime(2026, 11, 2, 5, 30, tzinfo=UTC),  # Mon 2 Nov 00:30 EST
        ):
            clock.now = created
            await agg.add_item(title=created.isoformat(), is_task=False)
        clock.now = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
        created_per_day = (await agg.stats(days=14))["created_per_day"]
        assert created_per_day == {"2026-10-31": 1, "2026-11-01": 2, "2026-11-02": 1}
    finally:
        await agg.cache.close()


async def test_daily_counts_honour_the_since_boundary_as_an_instant(make: Any) -> None:
    clock = _Clock(datetime(2026, 11, 13, 18, 0, tzinfo=UTC))
    agg = await _aggregator("Asia/Kolkata", clock)
    try:
        await agg.add_item(title="before", is_task=False)
        clock.now = datetime(2026, 11, 13, 19, 0, tzinfo=UTC)
        await agg.add_item(title="after", is_task=False)
        since = datetime(2026, 11, 14, 0, 0, tzinfo=agg.local_day.zone)  # 18:30Z
        counts = await agg.cache.count_by_day("created_at", since=since, zone="Asia/Kolkata")
        assert counts == {"2026-11-14": 1}
    finally:
        await agg.cache.close()


async def test_daily_counts_reject_an_unknown_column(make: Any) -> None:
    agg = await make("UTC", AFTER_IST_MIDNIGHT)
    with pytest.raises(ValidationError, match="cannot bucket"):
        await agg.cache.count_by_day(
            "due_at", since=AFTER_IST_MIDNIGHT - timedelta(days=1), zone="UTC"
        )


async def test_cache_rejects_a_naive_boundary(make: Any) -> None:
    agg = await make("UTC", AFTER_IST_MIDNIGHT)
    with pytest.raises(ValueError, match="naive"):
        await agg.cache.count_item_rows(due_before=datetime(2026, 11, 14))
