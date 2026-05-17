"""Row ↔ domain object mapping for the SQLite adapter."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def row_to_item(row: sqlite3.Row, tag_ids: frozenset[TagId]) -> Item:
    """Build an Item domain object from a DB row and its associated tag IDs."""
    return Item(
        id=ItemId(row["id"]),
        title=row["title"],
        body=row["body"],
        is_task=bool(row["is_task"]),
        done=bool(row["done"]),
        done_at=_parse_dt(row["done_at"]),
        due_at=_parse_dt(row["due_at"]),
        snoozed_until=_parse_dt(row["snoozed_until"]),
        project_id=ProjectId(row["project_id"]) if row["project_id"] else None,
        tag_ids=tag_ids,
        created_at=_parse_dt(row["created_at"]),  # type: ignore[arg-type]
        updated_at=_parse_dt(row["updated_at"]),  # type: ignore[arg-type]
        archived=bool(row["archived"]),
    )


def item_to_params(item: Item) -> dict[str, Any]:
    """Serialize an Item to a named-parameter dict for SQL execution."""
    return {
        "id": item.id,
        "title": item.title,
        "body": item.body,
        "is_task": int(item.is_task),
        "done": int(item.done),
        "done_at": item.done_at.isoformat() if item.done_at else None,
        "due_at": item.due_at.isoformat() if item.due_at else None,
        "snoozed_until": item.snoozed_until.isoformat() if item.snoozed_until else None,
        "project_id": item.project_id,
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
        "archived": int(item.archived),
    }


def row_to_project(row: sqlite3.Row) -> Project:
    """Build a Project domain object from a DB row."""
    return Project(
        id=ProjectId(row["id"]),
        name=row["name"],
        parent_id=ProjectId(row["parent_id"]) if row["parent_id"] else None,
        archived=bool(row["archived"]),
        created_at=_parse_dt(row["created_at"]),  # type: ignore[arg-type]
        updated_at=_parse_dt(row["updated_at"]),  # type: ignore[arg-type]
    )


def row_to_tag(row: sqlite3.Row) -> Tag:
    """Build a Tag domain object from a DB row."""
    return Tag(id=TagId(row["id"]), name=row["name"])
