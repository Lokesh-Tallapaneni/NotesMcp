"""The shared clock type, its UTC default, and calendar days in a configured zone."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from notesmcp.core.clock import UTC_ZONE, Clock, LocalDay, load_zone, utc_now
from notesmcp.core.errors import ConfigError


def test_the_default_clock_is_timezone_aware_utc_and_current() -> None:
    now = utc_now()
    assert now.tzinfo is UTC
    assert abs(datetime.now(UTC) - now) < timedelta(seconds=5)


def test_a_fixed_function_satisfies_the_clock_type() -> None:
    pinned = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    clock: Clock = lambda: pinned  # noqa: E731
    assert clock() == pinned


# ---------------------------------------------------------------- LocalDay

IST = load_zone("Asia/Kolkata")
NEW_YORK = load_zone("America/New_York")


def _at(moment: datetime, zone: ZoneInfo = UTC_ZONE) -> LocalDay:
    return LocalDay(zone=zone, clock=lambda: moment)


def test_the_default_local_day_is_utc() -> None:
    day = _at(datetime(2026, 11, 13, 23, 59, tzinfo=UTC))
    assert day.zone_name == "UTC"
    assert day.today() == date(2026, 11, 13)
    assert day.start_of(day.today()) == datetime(2026, 11, 13, tzinfo=UTC)


@pytest.mark.parametrize(
    ("now", "today"),
    [
        # 01:30 on the 14th in India.
        (datetime(2026, 11, 13, 20, 0, tzinfo=UTC), date(2026, 11, 14)),
        # 22:30 on the 13th in India.
        (datetime(2026, 11, 13, 17, 0, tzinfo=UTC), date(2026, 11, 13)),
    ],
)
def test_today_is_the_calendar_day_in_the_zone(now: datetime, today: date) -> None:
    assert _at(now, IST).today() == today


def test_now_carries_the_zone_and_the_same_instant() -> None:
    moment = datetime(2026, 11, 13, 20, 0, tzinfo=UTC)
    now = _at(moment, IST).now()
    assert now == moment
    assert now.tzinfo is IST and now.hour == 1 and now.minute == 30


def test_start_of_a_day_is_local_midnight_as_utc() -> None:
    start = _at(datetime(2026, 11, 13, 20, 0, tzinfo=UTC), IST).start_of(date(2026, 11, 14))
    assert start == datetime(2026, 11, 13, 18, 30, tzinfo=UTC)
    assert start.tzinfo is UTC


@pytest.mark.parametrize(
    ("day", "hours"),
    [
        (date(2026, 3, 8), 23),  # clocks spring forward in New York
        (date(2026, 11, 1), 25),  # clocks fall back
        (date(2026, 11, 2), 24),
    ],
)
def test_days_across_a_dst_change_have_23_or_25_hours(day: date, hours: int) -> None:
    local = _at(datetime(2026, 1, 1, tzinfo=UTC), NEW_YORK)
    length = local.start_of(day + timedelta(days=1)) - local.start_of(day)
    assert length == timedelta(hours=hours)


def test_date_of_uses_the_zone_not_the_offset_the_value_carries() -> None:
    day = _at(datetime(2026, 11, 13, tzinfo=UTC), IST)
    late_utc = datetime(2026, 11, 13, 19, 0, tzinfo=UTC)
    assert day.date_of(late_utc) == date(2026, 11, 14)


def test_date_of_rejects_a_naive_datetime() -> None:
    with pytest.raises(ValueError, match="naive"):
        _at(datetime(2026, 11, 13, tzinfo=UTC)).date_of(datetime(2026, 11, 13))


@pytest.mark.parametrize("name", ["Asia/Kolkata", "America/New_York", "UTC", "Europe/London"])
def test_load_zone_accepts_iana_names(name: str) -> None:
    assert load_zone(name).key == name


@pytest.mark.parametrize("name", ["Mars/Olympus_Mons", "", "IST+5:30", "../etc/passwd"])
def test_load_zone_rejects_unknown_names_with_a_config_error(name: str) -> None:
    with pytest.raises(ConfigError, match="not a known IANA time zone"):
        load_zone(name)
