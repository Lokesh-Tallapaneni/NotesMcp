"""Time helpers shared across SourceProvider implementations.

Each source previously carried its own copy of `_ms_since`, `_parse_iso`, and a
delta-seconds-to-wallclock conversion (named `_parse_reset` in azure/todoist and
`_parse_retry_after` in notion). Consolidating here keeps drift impossible —
any change to ISO parsing or rate-limit reset semantics happens in one place.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def ms_since(t0: datetime) -> int:
    """Milliseconds elapsed since ``t0`` (used for SyncResult.duration_ms)."""
    return int((datetime.now(UTC) - t0).total_seconds() * 1000)


def parse_iso(value: Any) -> datetime | None:
    """Parse an ISO 8601 timestamp, accepting trailing ``Z`` as UTC.

    Returns ``None`` for empty / non-string input so upstream JSON shapes
    that omit optional timestamps pass through cleanly.
    """
    if not isinstance(value, str) or not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def delta_seconds_to_wallclock(value: str | None) -> datetime | None:
    """Convert a delta-seconds header value (Retry-After / X-RateLimit-Reset)
    into an absolute UTC wallclock.

    Azure DevOps, Todoist, and Notion all surface their reset window as a
    seconds-from-now integer. Returns ``None`` for empty input or values that
    don't parse as an integer.
    """
    if not value:
        return None
    try:
        secs = int(value)
    except ValueError:
        return None
    return datetime.fromtimestamp(datetime.now(UTC).timestamp() + secs, tz=UTC)


__all__ = ["delta_seconds_to_wallclock", "ms_since", "parse_iso"]
