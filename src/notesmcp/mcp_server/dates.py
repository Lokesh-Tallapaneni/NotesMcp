"""Parsers for date inputs. Stub: ISO only. Task 25 adds natural language."""

from __future__ import annotations

from datetime import UTC, datetime


def parse_when(value: str | datetime | None) -> datetime | None:
    """Parse an ISO string or passthrough a datetime; return None for None."""
    if value is None or isinstance(value, datetime):
        return value
    out = datetime.fromisoformat(value)
    return out if out.tzinfo else out.replace(tzinfo=UTC)
