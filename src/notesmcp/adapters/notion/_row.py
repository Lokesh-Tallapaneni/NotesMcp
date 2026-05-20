"""Row <-> domain object mapping for the Notion adapter cache."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def row_to_item(row: dict[str, Any], tag_ids: frozenset[TagId]) -> Item:
    done = bool(row["done"])
    return Item(
        id=ItemId(row["id"]),
        title=row["title"],
        body=row["body"],
        is_task=True,
        done=done,
        done_at=_parse_dt(row["done_at"]) if done else None,
        due_at=_parse_dt(row["due_at"]),
        snoozed_until=_parse_dt(row["snoozed_until"]),
        project_id=ProjectId(row["project_id"]) if row["project_id"] else None,
        tag_ids=tag_ids,
        created_at=_parse_dt(row["created_at"]),  # type: ignore[arg-type]
        updated_at=_parse_dt(row["updated_at"]),  # type: ignore[arg-type]
        archived=bool(row["archived"]),
    )


def item_to_cache_params(item: Item, *, nt_id: str) -> dict[str, Any]:
    return {
        "id": item.id,
        "nt_id": nt_id,
        "title": item.title,
        "body": item.body,
        "done": int(item.done),
        "done_at": item.done_at.isoformat() if item.done_at else None,
        "due_at": item.due_at.isoformat() if item.due_at else None,
        "snoozed_until": item.snoozed_until.isoformat() if item.snoozed_until else None,
        "project_id": item.project_id,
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


def project_to_cache_params(project: Project) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "parent_id": project.parent_id,
        "archived": int(project.archived),
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
    }


def row_to_tag(row: dict[str, Any]) -> Tag:
    return Tag(id=TagId(row["id"]), name=row["name"])


def tag_to_cache_params(tag: Tag) -> dict[str, Any]:
    return {"id": tag.id, "name": tag.name}
