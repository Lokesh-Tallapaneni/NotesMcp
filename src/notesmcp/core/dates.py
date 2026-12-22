"""Parsers for date inputs (ISO + natural language).

Lives in ``core/`` because date parsing is domain logic — several operations
and the web layer parse dates too, so keeping it in ``mcp_server/`` forced
those importers across a transport boundary (F3). The MCP server keeps a
one-line re-export shim so external callers of ``mcp_server.dates`` are
unaffected.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta

from notesmcp.core.clock import LocalDay
from notesmcp.core.errors import ValidationError


def parse_when(
    value: str | datetime | None, *, day: LocalDay, field: str | None = None
) -> datetime | None:
    """Parse an ISO string or natural-language date; passthrough datetime; return None for None.

    A value with a UTC offset keeps it; an offset is only read in ISO 8601 form
    (``2026-11-20T09:00+05:30``), so words with an offset (``tomorrow +05:30``) or a bare offset
    are refused rather than misread. Anything without one is wall time in ``day``'s zone. A
    plain date (``2026-11-20``) is local midnight, and so is every day word without a time of
    day (``today``, ``tomorrow``, ``yesterday``, ``in 3 days``, ``friday``, ``next thu``), so
    ``due_before: "today"`` means before today began, the same line the Today view's overdue
    bucket draws. A time of day or a smaller unit keeps the time (``tomorrow 9am``, ``now``,
    ``in 2 hours``).

    An unreadable value raises ``ValueError``, or ``ValidationError`` naming ``field`` when one
    is given (callers that answer a request pass it, so a bad date is a 422 and not a 500).
    """
    if value is None or isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        reason = f"must be a date or time as text, not {type(value).__name__}"
        if field is not None:
            raise ValidationError(field=field, reason=reason)
        raise ValueError(reason)
    try:
        return _read_when(value, day)
    except ValueError as error:
        if field is None:
            raise
        raise ValidationError(field=field, reason=DATE_HELP) from error


DATE_HELP = (
    'Use a date such as 2026-12-01, or words such as "tomorrow 9am", "in 3 days" or "next friday".'
)

# --- The date phrases people type -----------------------------------------------------------
# One grammar for every place a date is typed (the capture box, date fields, the Android app):
# claudedocs/round4-contract.md section 4 lists the same table, and the web capture parser
# (NM.parseCapture in static/ds.js) uses the same pattern. Tests hold all three together.
#
#   today | tomorrow | tmrw                  weekday ("fri", "friday")
#   next|this + weekday ("next fri")          in N days | in N weeks
#   next week (the Monday that starts it)
#   month day [year]   ("dec 4", "december 4th", "dec 4 2027", "december 4th, 2027")
#   day month [year]   ("4 dec", "4th of december", "4 dec 2027")
#   an ISO date        ("2026-12-01")
#
# A month and day without a year is the next such day, today included. Numeric forms such as
# "5/1" are ambiguous between countries and are not read.
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DAY_NUMBER = r"(?:[12]\d|3[01]|0?[1-9])(?:st|nd|rd|th)?"
_WEEKDAY = (
    r"(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|"
    r"fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
)
# The phrase alone (anchored): what the capture box lifts out of a title and sends here.
CAPTURE_DATE_PHRASE = re.compile(
    r"^(?:today|tomorrow|tmrw|next\s+week|\d{4}-\d{2}-\d{2}|(?:next|this)\s+"
    + _WEEKDAY
    + r"|"
    + _WEEKDAY
    + r"|in\s+\d{1,3}\s+(?:days?|weeks?)|"
    + _MONTH
    + r"\s+"
    + _DAY_NUMBER
    + r"(?:,?\s+\d{4})?|"
    + _DAY_NUMBER
    + r"\s+(?:of\s+)?"
    + _MONTH
    + r"(?:,?\s+\d{4})?)$",
    re.IGNORECASE,
)
_MONTH_FIRST = re.compile(
    r"^(?:on\s+)?(?P<month>"
    + _MONTH
    + r")\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(?P<year>\d{4}))?$",
    re.IGNORECASE,
)
_DAY_FIRST = re.compile(
    r"^(?:on\s+)?(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<month>"
    + _MONTH
    + r")(?:,?\s+(?P<year>\d{4}))?$",
    re.IGNORECASE,
)
_MONTH_NUMBER = {
    name: n
    for n, name in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
        start=1,
    )
}


def _month_day(value: str, day: LocalDay) -> datetime | None:
    """A month and day ("dec 4", "4th of december 2027") as local midnight, else None.

    Without a year it is the next such day, today included (dateparser would skip to next year
    once today's midnight has passed).
    """
    m = _MONTH_FIRST.match(value) or _DAY_FIRST.match(value)
    if m is None:
        return None
    month = _MONTH_NUMBER[m.group("month")[:3].lower()]
    number = int(m.group("day"))
    today = day.today()
    year = int(m.group("year")) if m.group("year") else today.year
    try:
        when = date(year, month, number)
        if not m.group("year") and when < today:
            when = date(year + 1, month, number)
    except ValueError as error:  # 31 feb, 30 feb in a leap year's neighbour...
        raise ValueError(f"no such day: {value!r}") from error
    return datetime(when.year, when.month, when.day, tzinfo=day.zone)


# Typed in a date field ("end of next month"), never lifted out of a capture title.
_END_OF = re.compile(
    r"^end\s+of\s+(?:the\s+)?(?:(?P<which>this|next)\s+)?(?P<unit>month|year)$", re.IGNORECASE
)


def _end_of(value: str, day: LocalDay) -> datetime | None:
    """The last day of this or next month or year, at local midnight; None for other words."""
    m = _END_OF.match(value)
    if m is None:
        return None
    today = day.today()
    ahead = 1 if (m.group("which") or "").lower() == "next" else 0
    if m.group("unit").lower() == "year":
        last = date(today.year + ahead, 12, 31)
    else:
        months = today.year * 12 + today.month - 1 + ahead
        year, month = divmod(months, 12)
        last = date(year, month + 1, calendar.monthrange(year, month + 1)[1])
    return datetime(last.year, last.month, last.day, tzinfo=day.zone)


# Words dateparser reads otherwise or not at all: "next week" is the Monday that starts it (as
# Android, the snooze presets and common task apps read it), "tmrw" is tomorrow.
_NEXT_WEEK = re.compile(r"^next\s+week$", re.IGNORECASE)
_TMRW = re.compile(r"\btmrw\b", re.IGNORECASE)


def _next_week(value: str, day: LocalDay) -> datetime | None:
    """Local midnight on the Monday of next week for "next week", else None."""
    if _NEXT_WEEK.match(value) is None:
        return None
    today = day.today()
    monday = today + timedelta(days=7 - today.weekday())
    return datetime(monday.year, monday.month, monday.day, tzinfo=day.zone)


# dateparser reads a bare weekday ("friday") but not "next friday" or "this friday".
_NEXT_WEEKDAY = re.compile(
    r"^(?:next|this)\s+(mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|"
    r"fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b",
    re.IGNORECASE,
)


# A UTC offset outside ISO form ("tomorrow +05:30", "+05:30"): words cannot carry one reliably.
_LOOSE_OFFSET = re.compile(r"(?:^|\s)(?:[+-]\d{1,2}:?\d{2}|UTC[+-]\d{1,2}(?::?\d{2})?)$", re.I)
# Words that fix a time of day, or a unit smaller than a day: the time is kept.
_HAS_TIME = re.compile(
    r"\d\s*(?:am|pm)\b|\d:\d|\b(?:now|noon|midnight|hours?|hrs?|minutes?|mins?|seconds?|secs?)\b",
    re.I,
)


# A "+" in a URL query decodes to a space: "...T00:00:00+05:30" arrives as "...T00:00:00 05:30".
_SPACE_BEFORE_OFFSET = re.compile(r"(T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?) (\d{2}:\d{2})$")


def _read_when(value: str, day: LocalDay) -> datetime:
    value = _SPACE_BEFORE_OFFSET.sub(r"\1+\2", value.strip())
    # Try ISO first — cheap and unambiguous.
    try:
        out = datetime.fromisoformat(value)
        return out if out.tzinfo else out.replace(tzinfo=day.zone)
    except ValueError:
        pass
    if _LOOSE_OFFSET.search(value):
        raise ValueError(f"a UTC offset needs an ISO 8601 date and time: {value!r}")
    value = _TMRW.sub("tomorrow", value)
    keeps_time = bool(_HAS_TIME.search(value))
    if not keeps_time:
        exact = (
            _month_day(value.strip(), day)
            or _end_of(value.strip(), day)
            or _next_week(value.strip(), day)
        )
        if exact is not None:
            return exact
    value = _NEXT_WEEKDAY.sub(r"\1", value.strip())  # the upcoming such day, as a bare name reads
    settings: dict[str, object] = {
        "RETURN_AS_TIMEZONE_AWARE": True,
        "TIMEZONE": day.zone_name,
        "PREFER_DATES_FROM": "future",
        # dateparser reads a naive base as wall time in TIMEZONE.
        "RELATIVE_BASE": day.now().replace(tzinfo=None),
    }
    import dateparser  # about 140 ms to import; only free-text dates need it

    parsed: datetime | None = dateparser.parse(value, settings=settings)
    if parsed is None:
        raise ValueError(f"unrecognized date: {value!r}")
    local = parsed.astimezone(day.zone) if parsed.tzinfo else parsed.replace(tzinfo=day.zone)
    if keeps_time:
        return local
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def require_when(field: str, raw: str, *, day: LocalDay) -> datetime:
    """Parse a required date input; raise ValidationError for empty/unparseable input."""
    try:
        when = parse_when(raw, day=day)
    except ValueError as e:
        raise ValidationError(field=field, reason=DATE_HELP) from e
    if when is None:
        raise ValidationError(field=field, reason=DATE_HELP)
    return when


__all__ = ["parse_when", "require_when"]
