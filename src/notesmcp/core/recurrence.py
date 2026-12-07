"""Repeat rules for tasks: parse a phrase, print it back, and find the next due date."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Literal

from notesmcp.core.errors import ValidationError

Unit = Literal["days", "weeks", "months", "years", "weekdays"]
MAX_INTERVAL = 365
_UNIT_WORDS: dict[str, Unit] = {
    "day": "days",
    "days": "days",
    "daily": "days",
    "week": "weeks",
    "weeks": "weeks",
    "weekly": "weeks",
    "month": "months",
    "months": "months",
    "monthly": "months",
    "year": "years",
    "years": "years",
    "yearly": "years",
    "annually": "years",
}
_ADVERBS = {"daily", "weekly", "monthly", "yearly", "annually"}
_STORED_UNITS = {"days", "weeks", "months", "years", "weekdays"}
_EVERY_N = re.compile(r"^(?:every|each)\s+(\d+)\s+(day|days|week|weeks|month|months|year|years)$")
_EVERY_ONE = re.compile(r"^(?:every|each)\s+(day|week|month|year|weekday)$")
_OTHER = re.compile(r"^(?:every|each)\s+other\s+(day|week|month|year)$")


@dataclass(slots=True, frozen=True)
class Rule:
    """Repeat every ``interval`` ``unit`` (``weekdays`` skips Saturday and Sunday)."""

    interval: int
    unit: Unit

    def key(self) -> str:
        """The stored form, e.g. ``weeks:2``."""
        return f"{self.unit}:{self.interval}"

    def label(self) -> str:
        """The phrase shown to people."""
        if self.unit == "weekdays":
            return "Every weekday"
        if self.interval == 1:
            return {"days": "Daily", "weeks": "Weekly", "months": "Monthly", "years": "Yearly"}[
                self.unit
            ]
        singular = {"days": "day", "weeks": "week", "months": "month", "years": "year"}[self.unit]
        if self.interval == 2:
            return f"Every other {singular}"
        return f"Every {self.interval} {self.unit}"


def parse_rule(text: str) -> Rule:
    """Read daily, every 2 weeks, every other month, every weekday, or a stored key."""
    raw = " ".join(text.lower().split())
    unit_text, _, number = raw.partition(":")
    if unit_text in _STORED_UNITS and number.isdigit():
        return _rule(int(number), "weekdays" if unit_text == "weekdays" else _UNIT_WORDS[unit_text])
    if raw in ("weekdays", "every weekday", "each weekday"):
        return Rule(1, "weekdays")
    if raw in _ADVERBS:
        return Rule(1, _UNIT_WORDS[raw])
    if (m := _EVERY_N.match(raw)) is not None:
        return _rule(int(m.group(1)), _UNIT_WORDS[m.group(2)])
    if (m := _OTHER.match(raw)) is not None:
        return Rule(2, _UNIT_WORDS[m.group(1)])
    if (m := _EVERY_ONE.match(raw)) is not None:
        return Rule(1, "weekdays" if m.group(1) == "weekday" else _UNIT_WORDS[m.group(1)])
    raise ValidationError(
        field="repeat",
        reason=(
            f"cannot read '{text}'. Try daily, weekly, monthly, yearly, every weekday, "
            "every 2 weeks, or every other month"
        ),
    )


def _rule(interval: int, unit: Unit) -> Rule:
    if not 1 <= interval <= MAX_INTERVAL:
        raise ValidationError(field="repeat", reason=f"must repeat every 1 to {MAX_INTERVAL}")
    if unit == "weekdays" and interval != 1:
        raise ValidationError(
            field="repeat", reason="every weekday has no interval; use weekdays:1"
        )
    return Rule(interval, unit)


def _steps_to_skip(rule: Rule, wall: datetime, after_wall: datetime) -> int:
    """Whole periods surely before ``after_wall``; one is kept back for DST and month ends."""
    if after_wall <= wall:
        return 0
    if rule.unit in ("months", "years"):
        months = (after_wall.year - wall.year) * 12 + after_wall.month - wall.month
        per = rule.interval * (12 if rule.unit == "years" else 1)
        return max(0, months // per - 1)
    days = (after_wall - wall).days
    if rule.unit == "weekdays":
        return max(0, days - 3)
    per = rule.interval * (7 if rule.unit == "weeks" else 1)
    return max(0, days // per - 1)


def _add_months(moment: datetime, months: int) -> datetime:
    index = moment.year * 12 + moment.month - 1 + months
    year, month = divmod(index, 12)
    day = min(moment.day, calendar.monthrange(year, month + 1)[1])
    return moment.replace(year=year, month=month + 1, day=day)


def next_due(rule: Rule, due: datetime, *, after: datetime, zone: tzinfo = UTC) -> datetime:
    """The first occurrence of the rule later than ``after``, stepping from ``due``.

    Stepping from the old due date keeps "the 1st of every month" on the 1st even when the task
    was finished late; a task finished many periods late jumps to the next future occurrence.
    Steps are taken on the wall clock of ``zone`` (the person's day), so "every week" stays on the
    same weekday and hour across a daylight-saving change, and "every weekday" skips the local
    Saturday and Sunday. The result is an aware UTC instant.
    """
    wall = due.astimezone(zone).replace(tzinfo=None)
    # Jump close to ``after`` first, so a due date years back is not walked one period at a time.
    step = _steps_to_skip(rule, wall, after.astimezone(zone).replace(tzinfo=None))
    while True:
        step += 1
        if rule.unit == "days":
            nxt = wall + timedelta(days=rule.interval * step)
        elif rule.unit == "weeks":
            nxt = wall + timedelta(weeks=rule.interval * step)
        elif rule.unit == "months":
            nxt = _add_months(wall, rule.interval * step)
        elif rule.unit == "years":
            nxt = _add_months(wall, 12 * rule.interval * step)
        else:
            nxt = wall + timedelta(days=step)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
        instant = nxt.replace(tzinfo=zone).astimezone(UTC)
        if instant > after:
            return instant
