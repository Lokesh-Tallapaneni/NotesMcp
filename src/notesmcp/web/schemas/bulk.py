"""Bulk operations over a filtered set of items."""

from __future__ import annotations

from pydantic import Field

from notesmcp.web.schemas._base import WireModel


class SkippedItemResponse(WireModel):
    """One item skipped during a bulk_* operation."""

    item_id: str
    source: str
    reason: str


class BulkResultResponse(WireModel):
    """Outcome of a bulk_snooze / bulk_archive / bulk_tag / bulk_update_items call."""

    matched: int
    applied: int
    skipped: int
    skipped_items: list[SkippedItemResponse]
    duration_ms: int
    applied_ids: list[str] = Field(default=[])
