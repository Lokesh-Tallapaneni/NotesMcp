from datetime import UTC, datetime, timedelta, timezone

import pytest

from notesmcp.core.clock import LocalDay, load_zone
from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.errors import ValidationError

UTC_DAY = LocalDay(clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC))
IST = load_zone("Asia/Kolkata")
# 01:30 on 14 Nov in India, still 13 Nov in UTC.
IST_AFTER_MIDNIGHT = LocalDay(zone=IST, clock=lambda: datetime(2026, 11, 13, 20, 0, tzinfo=UTC))


def test_none_returns_none() -> None:
    assert parse_when(None, day=UTC_DAY) is None


def test_iso_pass_through() -> None:
    out = parse_when("2026-05-18T09:00:00+00:00", day=UTC_DAY)
    assert out == datetime(2026, 5, 18, 9, 0, tzinfo=UTC)


def test_natural_language() -> None:
    out = parse_when("tomorrow 9am", day=UTC_DAY)
    assert out is not None
    assert out.date() == datetime(2026, 5, 18).date()
    assert out.hour == 9


def test_invalid_raises() -> None:
    with pytest.raises(ValueError):
        parse_when("clearly not a date string", day=UTC_DAY)


def test_require_when_reports_the_field() -> None:
    with pytest.raises(ValidationError, match="Use a date such as") as caught:
        require_when("until", "clearly not a date string", day=UTC_DAY)
    # The help is a sentence, shown as is; the field travels in details.
    assert caught.value.details()["field"] == "until"


def test_plain_date_in_utc_is_utc_midnight_as_before() -> None:
    out = parse_when("2026-11-20", day=UTC_DAY)
    assert out is not None and out.isoformat() == "2026-11-20T00:00:00+00:00"


def test_plain_date_is_local_midnight_in_the_configured_zone() -> None:
    out = parse_when("2026-11-20", day=IST_AFTER_MIDNIGHT)
    assert out is not None
    assert out.isoformat() == "2026-11-20T00:00:00+05:30"
    assert out == datetime(2026, 11, 19, 18, 30, tzinfo=UTC)


def test_naive_date_time_is_wall_time_in_the_configured_zone() -> None:
    out = parse_when("2026-11-20T09:00", day=IST_AFTER_MIDNIGHT)
    assert out == datetime(2026, 11, 20, 3, 30, tzinfo=UTC)


def test_an_explicit_offset_is_kept_as_given() -> None:
    out = parse_when("2026-11-20T09:00:00-05:00", day=IST_AFTER_MIDNIGHT)
    assert out is not None and out.utcoffset() == timedelta(hours=-5)
    assert out.tzinfo == timezone(timedelta(hours=-5))


def test_words_resolve_against_the_local_day() -> None:
    # It is already the 14th in India, so tomorrow is the 15th even though UTC says the 13th.
    out = parse_when("tomorrow 9am", day=IST_AFTER_MIDNIGHT)
    assert out is not None
    assert out.isoformat() == "2026-11-15T09:00:00+05:30"


def test_today_in_words_is_the_local_date() -> None:
    out = parse_when("today", day=IST_AFTER_MIDNIGHT)
    assert out is not None and out.date().isoformat() == "2026-11-14"


import pytest as _pytest  # noqa: E402

from notesmcp.core.clock import LocalDay  # noqa: E402
from notesmcp.core.dates import parse_when as _parse  # noqa: E402


class _FixedClock:
    """Sunday 15 November 2026, noon UTC."""

    def __call__(self):  # type: ignore[no-untyped-def]
        from datetime import UTC, datetime

        return datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


@_pytest.mark.parametrize(
    "text",
    ["friday", "next friday", "this friday", "Next Friday", "next FRIDAY", "next fri", "this fri"],
)
def test_a_weekday_with_next_or_this_means_the_upcoming_one(text: str) -> None:
    when = _parse(text, day=LocalDay(clock=_FixedClock()))
    assert when is not None and when.date().isoformat() == "2026-11-20"


@_pytest.mark.parametrize(
    "text", ["next fridayish", "nextfriday", "next", "next someday", "next frid"]
)
def test_text_that_only_looks_like_it_is_still_refused(text: str) -> None:
    with _pytest.raises(ValueError):
        _parse(text, day=LocalDay(clock=_FixedClock()))


def test_other_phrases_and_dates_still_read_as_before() -> None:
    day = LocalDay(clock=_FixedClock())
    assert _parse("tomorrow 9am", day=day).date().isoformat() == "2026-11-16"  # type: ignore[union-attr]
    assert _parse("2026-12-01", day=day).date().isoformat() == "2026-12-01"  # type: ignore[union-attr]


@_pytest.mark.parametrize(
    ("text", "iso"),
    [
        ("next thu", "2026-11-19"),
        ("this Mon", "2026-11-16"),
        ("next tues", "2026-11-17"),
        ("next sun", "2026-11-22"),
    ],
)
def test_an_abbreviated_weekday_with_next_means_the_upcoming_one(text: str, iso: str) -> None:
    when = _parse(text, day=LocalDay(clock=_FixedClock()))
    assert when is not None and when.date().isoformat() == iso


@_pytest.mark.parametrize(
    "text",
    ["2026-11-16T00:00:00 05:30", "2026-11-16T09:15 05:30", "2026-11-16T00:00:00+05:30"],
)
def test_an_offset_whose_plus_became_a_space_is_read(text: str) -> None:
    when = _parse(text, day=LocalDay(clock=_FixedClock()))
    assert when is not None and when.utcoffset() is not None
    assert when.utcoffset().total_seconds() == 5.5 * 3600  # type: ignore[union-attr]


def test_a_space_between_date_and_time_is_not_mistaken_for_an_offset() -> None:
    with _pytest.raises(ValueError):
        _parse("2026-11-16 99:99", day=LocalDay(clock=_FixedClock()))


@pytest.mark.parametrize("words", ["today", "tomorrow", "yesterday", "in 3 days", "friday"])
def test_day_words_without_a_time_are_local_midnight(words: str) -> None:
    out = parse_when(words, day=IST_AFTER_MIDNIGHT)
    assert out is not None and (out.hour, out.minute, out.second) == (0, 0, 0)
    assert out.utcoffset() == timedelta(hours=5, minutes=30)


def test_today_is_the_start_of_the_local_day() -> None:
    today = parse_when("today", day=IST_AFTER_MIDNIGHT)
    assert today == IST_AFTER_MIDNIGHT.start_of(IST_AFTER_MIDNIGHT.today())


@pytest.mark.parametrize(("words", "hour"), [("tomorrow 9am", 9), ("tomorrow at 17:30", 17)])
def test_a_time_of_day_is_kept(words: str, hour: int) -> None:
    out = parse_when(words, day=UTC_DAY)
    assert out is not None and out.hour == hour


def test_now_and_hours_keep_the_time() -> None:
    assert parse_when("now", day=UTC_DAY) == datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    out = parse_when("in 2 hours", day=UTC_DAY)
    assert out == datetime(2026, 5, 17, 14, 0, tzinfo=UTC)


@pytest.mark.parametrize("value", ["+05:30", "tomorrow +05:30", "10:00 +05:30", "friday UTC+5"])
def test_an_offset_outside_iso_form_is_refused(value: str) -> None:
    with pytest.raises(ValueError):
        parse_when(value, day=UTC_DAY)


def test_an_iso_offset_is_kept() -> None:
    out = parse_when("2026-11-24T10:00+05:30", day=UTC_DAY)
    assert out == datetime(2026, 11, 24, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("end of month", (2026, 5, 31)),
        ("end of this month", (2026, 5, 31)),
        ("End of next month", (2026, 6, 30)),
        ("end of the month", (2026, 5, 31)),
        ("end of year", (2026, 12, 31)),
        ("end of next year", (2027, 12, 31)),
    ],
)
def test_the_end_of_a_month_or_year_is_its_last_day(words: str, day: tuple[int, int, int]) -> None:
    """The update_project example ("end of next month") reads as the last day, at local midnight."""
    assert parse_when(words, day=UTC_DAY) == datetime(*day, tzinfo=UTC_DAY.zone)


def test_the_end_of_next_month_crosses_into_the_new_year() -> None:
    december = LocalDay(zone=IST, clock=lambda: datetime(2026, 12, 7, 20, 0, tzinfo=UTC))
    assert parse_when("end of next month", day=december) == datetime(2027, 1, 31, tzinfo=IST)
