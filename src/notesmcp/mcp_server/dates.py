"""Parsers for date inputs (ISO + natural language)."""

from __future__ import annotations

from datetime import UTC, datetime

import dateparser


def parse_when(
    value: str | datetime | None,
    *,
    relative_to: datetime | None = None,
) -> datetime | None:
    """Parse an ISO string or natural-language date; passthrough datetime; return None for None."""
    if value is None or isinstance(value, datetime):
        return value
    # Try ISO first — cheap and unambiguous.
    try:
        out = datetime.fromisoformat(value)
        return out if out.tzinfo else out.replace(tzinfo=UTC)
    except ValueError:
        pass
    settings: dict[str, object] = {
        "RETURN_AS_TIMEZONE_AWARE": True,
        "TIMEZONE": "UTC",
        "PREFER_DATES_FROM": "future",
    }
    if relative_to is not None:
        settings["RELATIVE_BASE"] = relative_to
    parsed = dateparser.parse(value, settings=settings)
    if parsed is None:
        raise ValueError(f"unrecognized date: {value!r}")
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
