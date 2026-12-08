"""Bulk operations over items picked by id or by a filter."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import WireModel


class BulkItemError(WireModel):
    """Why one item was not changed: the same code and message a single-item call gives."""

    code: str
    message: str


class BulkItemResultResponse(WireModel):
    """One item of a bulk call: changed (``previous`` holds the value before) or not (``error``)."""

    id: str
    source: str
    ok: bool
    error: BulkItemError | None = None
    previous: dict[str, Any] | None = None
    # Completing a repeating task: when the next copy is due.
    next_due: str | None = None


class BulkResultResponse(WireModel):
    """Outcome of bulk_update_items: one result per picked item, plus the counts."""

    matched: int
    applied: int
    skipped: int
    duration_ms: int
    results: list[BulkItemResultResponse]
