"""E1 (design E01): repeat phrases and the next due date."""

from __future__ import annotations

from datetime import UTC, datetime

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
