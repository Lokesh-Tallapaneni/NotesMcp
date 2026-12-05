"""Bulk operations over a filtered set of items."""

from __future__ import annotations

from pydantic import BaseModel


class SkippedItemResponse(BaseModel):
    """One item skipped during a bulk_* operation."""

    item_id: str
    source: str
    reason: str


class BulkResultResponse(BaseModel):
    """Outcome of a bulk_snooze / bulk_archive / bulk_tag / bulk_apply call."""

    matched: int
    applied: int
    skipped: int
    skipped_items: list[SkippedItemResponse]
    duration_ms: int
    applied_ids: list[str] = []
