"""Row <-> domain mapping shared across the aggregator collaborators."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag, is_local
from notesmcp.registry import lookup


def iso_to_dt(value: object) -> datetime | None:
    """Parse an ISO-8601 string back to datetime; None / empty pass through.

    Naive timestamps (legacy DBs that stored ``'2026-01-01'`` etc. without a
    zone) get treated as UTC so downstream arithmetic against a tz-aware
    ``datetime.now(UTC)`` does not raise. Real wall-clock skew is impossible
    to recover here — assuming UTC is the documented convention.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def row_to_item(row: dict[str, Any]) -> Item:
    """Map a raw cache row to a domain Item, preserving its `source` column."""
    return Item(
        id=ItemId(str(row["id"])),
        title=str(row["title"]),
        body=str(row["body"]) if row["body"] is not None else "",
        is_task=bool(row["is_task"]),
        done=bool(row["done"]),
        done_at=iso_to_dt(row["done_at"]),
        due_at=iso_to_dt(row["due_at"]),
        snoozed_until=iso_to_dt(row["snoozed_until"]),
        project_id=ProjectId(str(row["project_id"])) if row["project_id"] else None,
        tag_ids=frozenset(),  # item_tags join deferred
        created_at=iso_to_dt(row["created_at"]) or datetime.now(UTC),
        updated_at=iso_to_dt(row["updated_at"]) or datetime.now(UTC),
        archived=bool(row["archived"]),
        source=str(row["source"]),
        parent_id=ItemId(str(row["parent_item_id"])) if row.get("parent_item_id") else None,
        is_placeholder=bool(row.get("is_placeholder", 0)),
        assignee=row_assignee(row),
        assignee_id=row_assignee_id(row),
        # Every item read selects ROW_EXTRAS; a query that forgets them fails here, loudly.
        archived_at=iso_to_dt(row["archived_at"]),
        number=int(row["number"]) if row["number"] is not None else None,
        ref=row_ref(row),
    )


def item_ref(source: str, external_id: object, number: object) -> str | None:
    """The source's own number for the item where it has one, else this server's ``#123``."""
    if external_id and lookup.is_registered(source):
        own = lookup.get(source).item_ref
        ref = own(str(external_id)) if own is not None else None
        if ref:
            return ref
    return f"#{number}" if number is not None else None


def row_ref(row: Mapping[str, Any]) -> str | None:
    """``item_ref`` of a raw cache row."""
    return item_ref(str(row["source"]), row["external_id"], row["number"])


def row_assignee(row: dict[str, Any]) -> str | None:
    """The local assignee, else the one the item's source gave it (the synced_assignee column)."""
    return row["local_assignee"] or row["synced_assignee"] or None


def row_assignee_id(row: dict[str, Any]) -> str | None:
    """The id an assignee write takes for the item's assignee (a local item's name)."""
    if is_local(str(row["source"])):
        return row.get("local_assignee") or None
    return row.get("synced_assignee_id") or row.get("local_assignee") or None


def row_to_project(row: dict[str, Any]) -> Project:
    """Map a raw cache row to a domain Project."""
    return Project(
        id=ProjectId(str(row["id"])),
        name=str(row["name"]),
        parent_id=ProjectId(str(row["parent_id"])) if row["parent_id"] else None,
        archived=bool(row["archived"]),
        created_at=iso_to_dt(row["created_at"]) or datetime.now(UTC),
        updated_at=iso_to_dt(row["updated_at"]) or datetime.now(UTC),
    )


def row_to_tag(row: dict[str, Any]) -> Tag:
    """Map a raw cache row to a domain Tag."""
    return Tag(id=TagId(str(row["id"])), name=str(row["name"]))


def replace_tag_ids(item: Item, tag_ids: frozenset[TagId]) -> Item:
    return replace(item, tag_ids=tag_ids)


__all__ = [
    "iso_to_dt",
    "replace_tag_ids",
    "row_to_item",
    "row_to_project",
    "row_to_tag",
]
