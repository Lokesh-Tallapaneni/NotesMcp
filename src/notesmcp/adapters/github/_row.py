"""Row <-> domain object mapping for the GitHub adapter cache."""

from __future__ import annotations

from typing import Any

from notesmcp.adapters._row_utils import parse_dt as _parse_dt
from notesmcp.adapters.github._constants import IssueState
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, Project, Tag


def row_to_item(row: dict[str, Any], tag_ids: frozenset[TagId]) -> Item:
    """Build an Item from a gh_items row plus its associated tag IDs.

    Every GitHub-backed item is treated as a task. `done` derives from
    `state == "closed"`, and `done_at` mirrors `closed_at`.
    """
    state = row["state"]
    done = state == IssueState.CLOSED.value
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
        source="github",
    )


def item_to_cache_params(
    item: Item,
    *,
    gh_number: int,
    state: IssueState,
    closed_at: str | None,
    etag: str | None,
    created_at: str | None = None,
    updated_at: str | None = None,
) -> dict[str, Any]:
    """Serialize an Item plus GitHub-side fields into named params for `upsert_item`.

    `closed_at`, `created_at`, and `updated_at` are GitHub-side ISO strings;
    when `created_at`/`updated_at` are None, they fall back to the Item's
    domain timestamps. Local-only fields (due_at, snoozed_until, archived)
    come from the Item.
    """
    return {
        "id": item.id,
        "gh_number": gh_number,
        "title": item.title,
        "body": item.body,
        "state": state.value,
        "closed_at": closed_at,
        "due_at": item.due_at.isoformat() if item.due_at else None,
        "snoozed_until": item.snoozed_until.isoformat() if item.snoozed_until else None,
        "project_id": item.project_id,
        "created_at": created_at if created_at is not None else item.created_at.isoformat(),
        "updated_at": updated_at if updated_at is not None else item.updated_at.isoformat(),
        "archived": int(item.archived),
        "etag": etag,
    }


def row_to_project(row: dict[str, Any]) -> Project:
    """Build a Project from a gh_projects row. parent_id is cache-only."""
    return Project(
        id=ProjectId(row["id"]),
        name=row["name"],
        parent_id=ProjectId(row["parent_id"]) if row.get("parent_id") else None,
        archived=bool(row["archived"]),
        created_at=_parse_dt(row["created_at"]),  # type: ignore[arg-type]
        updated_at=_parse_dt(row["updated_at"]),  # type: ignore[arg-type]
    )


def project_to_cache_params(
    project: Project,
    *,
    gh_milestone_id: int,
    created_at: str | None = None,
    updated_at: str | None = None,
) -> dict[str, Any]:
    """Serialize a Project into named params for the cache `upsert_project` call.

    `created_at`/`updated_at` accept GitHub-side ISO strings; when None they
    fall back to the Project's domain timestamps.
    """
    return {
        "id": project.id,
        "gh_milestone_id": gh_milestone_id,
        "name": project.name,
        "parent_id": str(project.parent_id) if project.parent_id else None,
        "archived": int(project.archived),
        "created_at": created_at if created_at is not None else project.created_at.isoformat(),
        "updated_at": updated_at if updated_at is not None else project.updated_at.isoformat(),
    }


def row_to_tag(row: dict[str, Any]) -> Tag:
    """Build a Tag from a gh_tags row."""
    return Tag(id=TagId(row["id"]), name=row["name"])


def tag_to_cache_params(tag: Tag, *, gh_label_id: int) -> dict[str, Any]:
    """Serialize a Tag into named params for the cache `upsert_tag` call."""
    return {
        "id": tag.id,
        "gh_label_id": gh_label_id,
        "name": tag.name,
    }
