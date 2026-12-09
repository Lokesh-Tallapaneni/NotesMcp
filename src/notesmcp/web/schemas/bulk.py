"""Bulk operations over items picked by id or by a filter."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from notesmcp.web.schemas._base import WireModel


class BulkItemError(WireModel):
    """Why one item was not changed: the same code and message a single-item call gives."""

    code: str
    message: str
    # A record's rule breaks or the records still using it; left out when there is nothing.
    details: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)


class BulkItemResultResponse(WireModel):
    """One item of a bulk call: changed (``previous`` holds the value before) or not (``error``)."""

    id: str
    source: str
    ok: bool
    error: BulkItemError | None = None
    previous: dict[str, Any] | None = None
    # Completing a repeating task: when the next copy is due; left out for every other item.
    next_due: str | None = Field(default=None, exclude_if=lambda value: value is None)


class BulkResultResponse(WireModel):
    """Outcome of bulk_update_items: one result per picked item, plus the counts."""

    matched: int
    applied: int
    skipped: int
    duration_ms: int
    results: list[BulkItemResultResponse]
