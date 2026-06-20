"""Shared row helpers used by every storage adapter's row-mapping layer."""

from __future__ import annotations

from datetime import datetime

from notesmcp.core.ids import TagId


def parse_dt(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp, preserving None for nullable columns."""
    return datetime.fromisoformat(value) if value else None


def parse_tag_csv(value: str) -> frozenset[TagId]:
    """Split a comma-joined tag-id column into a frozenset of TagId values."""
    if not value:
        return frozenset()
    return frozenset(TagId(t) for t in value.split(","))
