"""Time helpers shared across SourceProvider implementations.

Rate-limit reset times are not here: the HTTP client base anchors them when the header arrives.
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


__all__ = ["ms_since", "parse_iso"]
