"""Parsers for date inputs (ISO + natural language).

Lives in ``core/`` because date parsing is domain logic — several operations
and the web layer parse dates too, so keeping it in ``mcp_server/`` forced
those importers across a transport boundary (F3). The MCP server keeps a
one-line re-export shim so external callers of ``mcp_server.dates`` are
unaffected.
"""

from __future__ import annotations

import re
from datetime import datetime

import dateparser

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
    keeps_time = bool(_HAS_TIME.search(value))
    value = _NEXT_WEEKDAY.sub(r"\1", value.strip())  # the upcoming such day, as a bare name reads
    settings: dict[str, object] = {
        "RETURN_AS_TIMEZONE_AWARE": True,
        "TIMEZONE": day.zone_name,
        "PREFER_DATES_FROM": "future",
        # dateparser reads a naive base as wall time in TIMEZONE.
        "RELATIVE_BASE": day.now().replace(tzinfo=None),
    }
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
