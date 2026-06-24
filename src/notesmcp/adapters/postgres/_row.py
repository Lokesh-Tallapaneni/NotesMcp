from __future__ import annotations

from typing import Any

from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag


def row_to_item(row: dict[str, Any], tag_ids: frozenset[TagId]) -> Item:
    return Item(
        id=ItemId(row["id"]),
        title=row["title"],
        body=row["body"],
        is_task=row["is_task"],
        done=row["done"],
        done_at=row["done_at"],
        due_at=row["due_at"],
        snoozed_until=row["snoozed_until"],
        project_id=ProjectId(row["project_id"]) if row["project_id"] else None,
        tag_ids=tag_ids,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        archived=row["archived"],
        source="local",
    )


def item_to_params(item: Item) -> dict[str, Any]:
    return {
        "id": item.id,
        "title": item.title,
        "body": item.body,
        "is_task": item.is_task,
        "done": item.done,
        "done_at": item.done_at,
        "due_at": item.due_at,
        "snoozed_until": item.snoozed_until,
        "project_id": item.project_id,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "archived": item.archived,
    }


def row_to_project(row: dict[str, Any]) -> Project:
    return Project(
        id=ProjectId(row["id"]),
        name=row["name"],
        parent_id=ProjectId(row["parent_id"]) if row["parent_id"] else None,
        archived=row["archived"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def row_to_tag(row: dict[str, Any]) -> Tag:
    return Tag(id=TagId(row["id"]), name=row["name"])
