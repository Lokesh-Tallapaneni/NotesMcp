"""Shared pagination limits for list-style read endpoints.

Every dashboard and enumeration op honours ``MAX_LIMIT`` so a hostile or
accidental huge result set can't grow the JSON payload past a few MB.
Operator-supplied ``limit`` values above ``MAX_LIMIT`` are clipped and
reported via each endpoint's ``truncated`` flag.

Context-specific page sizes that don't share the operator-facing default
(``_LINKS_PAGE_SIZE`` per direction, ``_LIST_TAGS_PAGE_SIZE``,
``_CONSOLE_PAGE_SIZE``, ``_CONSOLE_TRUNCATION_HINT``) stay in their own
route modules — they mean different things and shouldn't move together.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Generic, TypeVar

from notesmcp.core import limits
from notesmcp.core.errors import ValidationError

T = TypeVar("T")

DEFAULT_LIMIT: Final = limits.DEFAULT_PAGE_SIZE
MAX_LIMIT: Final = limits.MAX_PAGE_SIZE


def clip_limit(limit: int, maximum: int = MAX_LIMIT) -> int:
    """Clip an operator-supplied limit to the list's ``maximum``; below 1 is a validation error."""
    if limit < 1:
        raise ValidationError(field="limit", reason="must be at least 1")
    return min(limit, maximum)


def clip_offset(offset: int) -> int:
    """Clamp an operator-supplied offset to ``[0, ∞)``."""
    return max(0, offset)


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    """One window of an already-loaded list, with the fields every paged response reports."""

    window: list[T]
    truncated: bool
    next_offset: int | None
    total: int


def paged_window(rows: Sequence[T], offset: int, limit: int) -> Page[T]:
    """The ``[offset, offset + limit)`` slice of ``rows`` plus truncation and the next offset."""
    window = list(rows[offset : offset + limit])
    truncated = len(rows) > offset + limit
    return Page(
        window=window,
        truncated=truncated,
        next_offset=(offset + len(window)) if truncated else None,
        total=len(rows),
    )


def encode_cursor(order_by: str, order: str, sort_value: str, item_id: str) -> str:
    """Opaque keyset cursor bound to the ordering it was issued for."""
    raw = json.dumps([order_by, order, sort_value, item_id]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, order_by: str, order: str) -> tuple[str, str]:
    """``(sort_value, id)`` from a cursor, or a ValidationError if it is malformed or was issued
    for a different ordering (continuing across orderings would skip or repeat rows)."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        kind, direction, sort_value, item_id = json.loads(base64.urlsafe_b64decode(padded))
        if not (isinstance(sort_value, str) and isinstance(item_id, str)):
            raise ValueError("bad cursor fields")
    except (ValueError, TypeError) as exc:
        raise ValidationError(field="cursor", reason="not a valid cursor") from exc
    if (kind, direction) != (order_by, order):
        raise ValidationError(
            field="cursor", reason=f"was issued for order_by={kind} order={direction}"
        )
    return sort_value, item_id


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "Page",
    "clip_limit",
    "clip_offset",
    "decode_cursor",
    "encode_cursor",
    "paged_window",
]
