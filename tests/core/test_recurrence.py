"""E1 (design E01): repeat phrases and the next due date."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.core.recurrence import Rule, next_due, parse_rule


@pytest.mark.parametrize(
    ("text", "key", "label"),
    [
        ("daily", "days:1", "Daily"),
        ("Weekly", "weeks:1", "Weekly"),
        ("monthly", "months:1", "Monthly"),
        ("yearly", "years:1", "Yearly"),
        ("every day", "days:1", "Daily"),
        ("every 3 days", "days:3", "Every 3 days"),
        ("every  2   weeks", "weeks:2", "Every other week"),
        ("every other month", "months:2", "Every other month"),
        ("every weekday", "weekdays:1", "Every weekday"),
        ("weekdays", "weekdays:1", "Every weekday"),
        ("weeks:2", "weeks:2", "Every other week"),
    ],
)
def test_s01_phrases_read_and_print_back(text: str, key: str, label: str) -> None:
    rule = parse_rule(text)
    assert rule.key() == key and rule.label() == label
    assert parse_rule(rule.key()) == rule


@pytest.mark.parametrize(
    "text", ["", "sometimes", "every 0 days", "every 400 days", "every -1 days"]
)
def test_s02_unreadable_phrases_are_refused_with_examples(text: str) -> None:
    with pytest.raises(ValidationError) as err:
        parse_rule(text)
    assert err.value.field == "repeat"


def _d(y: int, m: int, d: int, h: int = 9) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


def test_s03_the_next_date_steps_from_the_old_due_date() -> None:
    assert next_due(Rule(1, "weeks"), _d(2026, 11, 2), after=_d(2026, 11, 3)) == _d(2026, 11, 9)
    assert next_due(Rule(1, "months"), _d(2026, 1, 31), after=_d(2026, 1, 31)) == _d(2026, 2, 28)
    assert next_due(Rule(1, "years"), _d(2024, 2, 29), after=_d(2024, 3, 1)) == _d(2025, 2, 28)


def test_s03_finishing_late_jumps_to_the_next_future_occurrence() -> None:
    late = next_due(Rule(1, "weeks"), _d(2026, 10, 1), after=_d(2026, 11, 25))
    assert late == _d(2026, 11, 26)


def test_s03_weekdays_skip_the_weekend() -> None:
    friday = _d(2026, 11, 27)
    assert friday.weekday() == 4
    assert next_due(Rule(1, "weekdays"), friday, after=friday) == _d(2026, 11, 30)


@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("daily", "every day"),
        ("weekly", "every week"),
        ("every other week", "every 2 weeks"),
        ("every 3 days", "every 3 days"),
        ("monthly", "every month"),
        ("yearly", "every year"),
        ("every weekday", "every weekday"),
    ],
)
def test_s04_the_text_sent_to_todoist(text: str, phrase: str) -> None:
    from notesmcp.core.recurrence import todoist_phrase

    assert todoist_phrase(parse_rule(text)) == phrase


NEW_YORK = ZoneInfo("America/New_York")


def _local(year: int, month: int, day: int, hour: int = 0) -> datetime:
    return datetime(year, month, day, hour, tzinfo=NEW_YORK).astimezone(UTC)


def _shown(moment: datetime) -> str:
    return moment.astimezone(NEW_YORK).strftime("%a %d %b %H:%M")


def test_a_weekly_repeat_keeps_its_local_weekday_and_hour_when_the_clocks_go_back() -> None:
    due = _local(2026, 10, 30)  # Fri, before the 1 Nov change
    nxt = next_due(Rule(1, "weeks"), due, after=_local(2026, 10, 30, 12), zone=NEW_YORK)
    assert _shown(nxt) == "Fri 06 Nov 00:00"


def test_a_weekly_repeat_keeps_its_local_hour_when_the_clocks_go_forward() -> None:
    due = _local(2026, 3, 6, 9)  # Fri 9:00, before the 8 Mar change
    nxt = next_due(Rule(1, "weeks"), due, after=_local(2026, 3, 6, 12), zone=NEW_YORK)
    assert _shown(nxt) == "Fri 13 Mar 09:00"


def test_every_weekday_skips_the_local_weekend_across_the_change() -> None:
    due = _local(2026, 10, 30)  # Fri
    nxt = next_due(Rule(1, "weekdays"), due, after=_local(2026, 10, 30, 12), zone=NEW_YORK)
    assert _shown(nxt) == "Mon 02 Nov 00:00"


def test_a_local_evening_task_does_not_skip_a_weekday_because_it_is_the_next_day_in_utc() -> None:
    due = _local(2026, 10, 29, 21)  # Thu 21:00 New York is already Fri in UTC
    nxt = next_due(Rule(1, "weekdays"), due, after=_local(2026, 10, 29, 22), zone=NEW_YORK)
    assert _shown(nxt) == "Fri 30 Oct 21:00"


def test_a_monthly_repeat_stays_on_the_first_at_local_midnight() -> None:
    due = _local(2026, 10, 1)
    nxt = next_due(Rule(1, "months"), due, after=_local(2026, 10, 1, 12), zone=NEW_YORK)
    assert _shown(nxt) == "Sun 01 Nov 00:00"


def test_a_zone_without_clock_changes_behaves_as_before() -> None:
    kolkata = ZoneInfo("Asia/Kolkata")
    due = datetime(2026, 10, 30, 0, tzinfo=kolkata).astimezone(UTC)
    nxt = next_due(Rule(1, "weeks"), due, after=due + timedelta(hours=1), zone=kolkata)
    assert nxt == due + timedelta(weeks=1)
