"""The one paging contract every list follows (API v2 R3).

A list takes ``limit`` and an opaque ``cursor`` and answers ``next_cursor`` (null on the last
page) with ``limit`` (the size it used) and, when cheap, ``total``. A limit above the list's
maximum is clamped; below 1 is a 422. A cursor is bound to the query it was issued for, so
reusing it with other filters is a 422 instead of a page that skips or repeats rows.
Offset cursors page a list that is read whole or by OFFSET; keyset cursors (``after``) page an
append-only log by id, so rows that arrive between pages are never repeated.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Generic, TypedDict, TypeVar

from notesmcp.core import limits
from notesmcp.core.errors import ValidationError

T = TypeVar("T")

DEFAULT_LIMIT: Final = limits.DEFAULT_PAGE_SIZE
MAX_LIMIT: Final = limits.MAX_PAGE_SIZE


class PageFields(TypedDict):
    """What every paged list answers beside its rows (``total`` is added where it is cheap)."""

    limit: int
    next_cursor: str | None


def clip_limit(limit: int, maximum: int = MAX_LIMIT) -> int:
    """Clip an operator-supplied limit to the list's ``maximum``; below 1 is a validation error."""
    if limit < 1:
        raise ValidationError(field="limit", reason="must be at least 1")
    return min(limit, maximum)


def query_fingerprint(*parts: object) -> str:
    """A short digest of the query a cursor belongs to (list name and every filter)."""
    raw = json.dumps(parts, sort_keys=True, default=str).encode()
    return hashlib.sha1(raw, usedforsecurity=False).hexdigest()[:12]


def _pack(kind: str, position: int | str | list[str], query: str) -> str:
    raw = json.dumps([kind, position, query]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unpack(cursor: str, kind: str, query: str) -> object:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        label, position, issued_for = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, TypeError) as exc:
        raise ValidationError(field="cursor", reason="not a valid cursor") from exc
    if label != kind or isinstance(position, bool):
        raise ValidationError(field="cursor", reason="not a valid cursor")
    if issued_for != query:
        raise ValidationError(field="cursor", reason="was issued for another list or other filters")
    return position


def offset_cursor(offset: int, query: str) -> str:
    """A cursor that resumes an OFFSET read at ``offset``."""
    return _pack("o", offset, query)


def read_offset_cursor(cursor: str | None, query: str) -> int:
    """The offset a cursor resumes at (0 without one)."""
    if cursor is None:
        return 0
    offset = _unpack(cursor, "o", query)
    if not isinstance(offset, int) or offset < 0:
        raise ValidationError(field="cursor", reason="not a valid cursor")
    return offset


def after_cursor(last: int | str, query: str) -> str:
    """A keyset cursor: the next page starts after the row whose key is ``last``."""
    return _pack("k", last, query)


def read_after_cursor(cursor: str | None, query: str) -> int | str | None:
    """The key a keyset cursor resumes after (None without one)."""
    if cursor is None:
        return None
    last = _unpack(cursor, "k", query)
    if not isinstance(last, int | str):
        raise ValidationError(field="cursor", reason="not a valid cursor")
    return last


def read_after_id(cursor: str | None, query: str) -> int | None:
    """``read_after_cursor`` for lists keyed by an integer id."""
    last = read_after_cursor(cursor, query)
    if last is not None and not isinstance(last, int):
        raise ValidationError(field="cursor", reason="not a valid cursor")
    return last


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    """One window of a list, with the fields every paged response reports."""

    window: list[T]
    next_cursor: str | None
    limit: int
    total: int | None = None


def paged_window(rows: Sequence[T], cursor: str | None, limit: int, query: str) -> Page[T]:
    """The page of already-loaded ``rows`` that ``cursor`` starts, and the cursor after it."""
    offset = read_offset_cursor(cursor, query)
    window = list(rows[offset : offset + limit])
    more = len(rows) > offset + limit
    return Page(
        window=window,
        next_cursor=offset_cursor(offset + len(window), query) if more else None,
        total=len(rows),
        limit=limit,
    )


def offset_page(rows: Sequence[T], cursor: str | None, limit: int, query: str) -> Page[T]:
    """The page ``cursor`` starts from rows read up to ``offset + limit + 1`` (no total known)."""
    offset = read_offset_cursor(cursor, query)
    window = list(rows[offset : offset + limit])
    more = len(rows) > offset + limit
    return Page(
        window=window,
        next_cursor=offset_cursor(offset + len(window), query) if more else None,
        limit=limit,
    )


def keyset_page(
    rows: Sequence[T], limit: int, query: str, key: Callable[[T], int | str]
) -> Page[T]:
    """A page from ``limit + 1`` rows read after a keyset cursor; the extra row only says more."""
    window = list(rows[:limit])
    more = len(rows) > limit
    return Page(
        window=window,
        next_cursor=after_cursor(key(window[-1]), query) if more and window else None,
        limit=limit,
    )


def item_cursor(sort_value: str, item_id: str, query: str) -> str:
    """A keyset cursor over items: the next page starts after ``(sort_value, item_id)``."""
    return _pack("i", [sort_value, item_id], query)


def read_item_cursor(cursor: str | None, query: str) -> tuple[str, str] | None:
    """The ``(sort_value, item_id)`` an item cursor resumes after (None without one)."""
    if cursor is None:
        return None
    position = _unpack(cursor, "i", query)
    if not (
        isinstance(position, list)
        and len(position) == 2
        and all(isinstance(part, str) for part in position)
    ):
        raise ValidationError(field="cursor", reason="not a valid cursor")
    return position[0], position[1]


def record_cursor(sort_value: str, record_id: str, query: str) -> str:
    """A keyset cursor over records: the next page starts after ``(sort_value, record_id)``;
    ``sort_value`` is the row's sort key as JSON text, so a number or a missing value survives."""
    return _pack("r", [sort_value, record_id], query)


def read_record_cursor(cursor: str | None, query: str) -> tuple[str, str] | None:
    """The ``(sort_value, record_id)`` a record cursor resumes after (None without one)."""
    if cursor is None:
        return None
    position = _unpack(cursor, "r", query)
    if not (
        isinstance(position, list)
        and len(position) == 2
        and all(isinstance(part, str) for part in position)
    ):
        raise ValidationError(field="cursor", reason="not a valid cursor")
    return position[0], position[1]


_Row = TypeVar("_Row")


@dataclass(slots=True, frozen=True)
class CappedBuckets(Generic[_Row]):
    """Named buckets cut to a cap: what is shown, whether each was cut, how many there are, and
    the cursor that resumes each cut bucket."""

    shown: dict[str, list[_Row]]
    truncated: dict[str, bool]
    totals: dict[str, int]
    next_cursor: dict[str, str | None]


def bucket_query(query: str, bucket: str) -> str:
    """The fingerprint one bucket's cursors carry, so a cursor never resumes another bucket."""
    return query_fingerprint(query, bucket)


def read_bucket_cursor(
    cursor: str | None, bucket: str | None, names: Sequence[str], query: str
) -> tuple[str, str] | None:
    """The ``(sort_value, item_id)`` a bucket page resumes after; a cursor needs its bucket."""
    if bucket is not None and bucket not in names:
        raise ValidationError(field="bucket", reason=f"must be one of {', '.join(names)}")
    if cursor is None:
        return None
    if bucket is None:
        raise ValidationError(field="bucket", reason="name the bucket the cursor came from")
    return read_item_cursor(cursor, bucket_query(query, bucket))


def cap_buckets(
    buckets: Mapping[str, Sequence[_Row]],
    cap: int,
    *,
    query: str,
    totals: Mapping[str, int],
    position: Callable[[str, _Row], tuple[str, str]],
) -> CappedBuckets[_Row]:
    """Show at most ``cap`` rows per bucket.

    Each bucket holds its rows from where the page starts, at least ``cap + 1`` when more
    follow; ``position`` is a row's ``(sort_value, item_id)`` in its bucket, so a cut bucket's
    cursor resumes after its last shown row even when rows are added or edited between pages.
    """
    shown = {name: list(rows[:cap]) for name, rows in buckets.items()}
    truncated = {name: len(rows) > cap for name, rows in buckets.items()}
    return CappedBuckets(
        shown=shown,
        truncated=truncated,
        totals={name: totals[name] for name in buckets},
        next_cursor={
            name: item_cursor(*position(name, shown[name][-1]), bucket_query(query, name))
            if truncated[name] and shown[name]
            else None
            for name in buckets
        },
    )


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "CappedBuckets",
    "Page",
    "PageFields",
    "after_cursor",
    "bucket_query",
    "cap_buckets",
    "clip_limit",
    "item_cursor",
    "keyset_page",
    "offset_cursor",
    "offset_page",
    "paged_window",
    "query_fingerprint",
    "read_after_cursor",
    "read_after_id",
    "read_bucket_cursor",
    "read_item_cursor",
    "read_offset_cursor",
]
