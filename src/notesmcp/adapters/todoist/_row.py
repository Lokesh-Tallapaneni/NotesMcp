"""Row ↔ domain object mapping for the Todoist adapter cache."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from notesmcp.adapters._row_utils import parse_dt as _parse_dt
from notesmcp.adapters.todoist._mapping import ItemState
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag


def row_to_item(row: dict[str, Any], tag_ids: frozenset[TagId]) -> Item:
    """Build an Item from a td_items row plus its associated tag IDs.

    Every Todoist-backed item is treated as a task. `done` derives from
    `state == ItemState.CLOSED`, and `done_at` mirrors `closed_at`.
    """
    done = row["state"] == ItemState.CLOSED
    return Item(
        id=ItemId(row["id"]),
        title=row["title"],
        body=row["body"],
        is_task=True,
        done=done,
        done_at=_parse_dt(row["closed_at"]) if done else None,
        due_at=_parse_dt(row["due_at"]),
        snoozed_until=_parse_dt(row["snoozed_until"]),
        project_id=ProjectId(row["project_id"]) if row["project_id"] else None,
        tag_ids=tag_ids,
        created_at=_parse_dt(row["created_at"]),  # type: ignore[arg-type]
        updated_at=_parse_dt(row["updated_at"]),  # type: ignore[arg-type]
        archived=bool(row["archived"]),
        source="todoist",
    )


def item_to_cache_params(
    item: Item,
    *,
    td_id: str,
    state: str,
    closed_at: datetime | None,
    priority: int = 1,
) -> dict[str, Any]:
    return {
        "id": item.id,
        "td_id": td_id,
        "title": item.title,
        "body": item.body,
        "state": state,
        "closed_at": closed_at.isoformat() if closed_at else None,
        "due_at": item.due_at.isoformat() if item.due_at else None,
        "snoozed_until": item.snoozed_until.isoformat() if item.snoozed_until else None,
        "project_id": item.project_id,
        "priority": priority,
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
        "archived": int(item.archived),
    }


def row_to_project(row: dict[str, Any]) -> Project:
    return Project(
        id=ProjectId(row["id"]),
        name=row["name"],
        parent_id=ProjectId(row["parent_id"]) if row.get("parent_id") else None,
        archived=bool(row["archived"]),
        created_at=_parse_dt(row["created_at"]),  # type: ignore[arg-type]
        updated_at=_parse_dt(row["updated_at"]),  # type: ignore[arg-type]
    )


def project_to_cache_params(project: Project, *, td_id: str) -> dict[str, Any]:
    return {
        "id": project.id,
        "td_id": td_id,
        "name": project.name,
        "parent_id": project.parent_id,
        "archived": int(project.archived),
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
    }


def row_to_tag(row: dict[str, Any]) -> Tag:
    return Tag(id=TagId(row["id"]), name=row["name"])


def tag_to_cache_params(tag: Tag, *, td_id: str | None) -> dict[str, Any]:
    return {"id": tag.id, "td_id": td_id, "name": tag.name}
