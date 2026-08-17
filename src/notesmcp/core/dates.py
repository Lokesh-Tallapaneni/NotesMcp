"""Parsers for date inputs (ISO + natural language).

Lives in ``core/`` because date parsing is domain logic — several operations
and the web layer parse dates too, so keeping it in ``mcp_server/`` forced
those importers across a transport boundary (F3). The MCP server keeps a
one-line re-export shim so external callers of ``mcp_server.dates`` are
unaffected.
"""

from __future__ import annotations

from datetime import UTC, datetime

import dateparser

from notesmcp.core.errors import ValidationError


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
    parsed: datetime | None = dateparser.parse(value, settings=settings)
    if parsed is None:
        raise ValueError(f"unrecognized date: {value!r}")
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def require_when(
    field: str,
    raw: str,
    *,
    relative_to: datetime | None = None,
) -> datetime:
    """Parse a required date input; raise ValidationError for empty/unparseable input."""
    try:
        when = parse_when(raw, relative_to=relative_to)
    except ValueError as e:
        raise ValidationError(field=field, reason="must be ISO 8601 or natural language") from e
    if when is None:
        raise ValidationError(field=field, reason="must be ISO 8601 or natural language")
    return when


__all__ = ["parse_when", "require_when"]
