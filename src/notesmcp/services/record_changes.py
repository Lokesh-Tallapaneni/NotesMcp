"""A record's change log: who changed which field from what to what, and when."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError
from notesmcp.security.scope import current_actor
from notesmcp.services.pagination import clip_limit, keyset_page, query_fingerprint, read_after_id

MAX_PAGE = 100


class RecordChange(TypedDict):
    """One entry: ``op`` is create, update, archive or restore; ``diff`` maps a field to
    ``[old, new]`` (None for archive and restore)."""

    id: int
    op: str
    actor: str
    actor_kind: str
    diff: dict[str, list[Any]] | None
    at: str


@dataclass(frozen=True, slots=True)
class RecordChanges:
    items: list[RecordChange]
    next_cursor: str | None
    limit: int
    # Not counted: a record's history is read newest first, a page at a time.
    total: int | None = None


def field_diff(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, list[Any]]:
    """``{field: [old, new]}`` for every field whose value differs; a missing value is None."""
    names = [*after, *(name for name in before if name not in after)]
    return {
        name: [before.get(name), after.get(name)]
        for name in names
        if before.get(name) != after.get(name)
    }


async def log_change(
    agg: AggregatorService, record_id: str, op: str, diff: Mapping[str, Any] | None = None
) -> None:
    """Log a change by the current caller; the server itself is logged as "web", a person."""
    actor = current_actor()
    await agg.cache.records.add_record_change(
        record_id,
        op,
        actor=actor.label if actor is not None else "web",
        actor_kind=actor.kind if actor is not None else "person",
        diff=diff,
    )


async def delete_logged(agg: AggregatorService, record_id: str) -> None:
    """Delete a record for good and log it for automations and webhooks; call it in a write
    block, after the guards. Its values stay only in what one of them has still to read."""
    actor = current_actor()
    store = agg.cache.records
    await store.add_record_deletion(
        record_id,
        actor=actor.label if actor is not None else "web",
        actor_kind=actor.kind if actor is not None else "person",
    )
    await store.delete_record(record_id)
    await store.clear_deleted_record_events(record_id)


async def list_record_changes(
    agg: AggregatorService, record_id: str, *, limit: int = 50, cursor: str | None = None
) -> RecordChanges:
    """A record's History, newest first; changes made between pages never repeat."""
    size, query = clip_limit(limit, MAX_PAGE), query_fingerprint("record_changes", record_id)
    if await agg.cache.records.get_record(record_id) is None:
        raise NotFoundError(f"record not found: {record_id}")
    rows = await agg.cache.records.list_record_changes(
        record_id, limit=size + 1, before_id=read_after_id(cursor, query)
    )
    page = keyset_page(rows, size, query, lambda r: int(r["id"]))
    items = [
        RecordChange(
            id=int(row["id"]),
            op=str(row["op"]),
            actor=str(row["actor"]),
            actor_kind=str(row["actor_kind"]),
            diff=row["diff"],
            at=str(row["at"]),
        )
        for row in page.window
    ]
    return RecordChanges(items=items, next_cursor=page.next_cursor, limit=page.limit)
