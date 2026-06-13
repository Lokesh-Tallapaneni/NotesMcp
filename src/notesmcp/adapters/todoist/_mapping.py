"""Sync API payload ↔ domain / cache-row mapping for the Todoist adapter.

Pure functions: no I/O, no cache or client coupling.

ID conventions:
- Item cache id:    f"td-task-{td_id}"
- Project cache id: f"td-project-{td_id}"
- Label cache id:   f"td-label-{td_id}"
- Synthetic tag ids (no Todoist label backing):
    f"td-tag-p1" / f"td-tag-p2" / f"td-tag-p3"
    f"td-tag-section:{section_name}"
"""

from __future__ import annotations

from typing import Any

from notesmcp.core.models import Item

# Cache id helpers ---------------------------------------------------------


def item_cache_id(td_id: str) -> str:
    return f"td-task-{td_id}"


def project_cache_id(td_id: str) -> str:
    return f"td-project-{td_id}"


def label_cache_id(td_id: str) -> str:
    return f"td-label-{td_id}"


def synthetic_priority_tag_id(priority: int) -> str:
    """Todoist priority 4 (urgent) → 'p1', 3 → 'p2', 2 → 'p3', 1 → no tag."""
    name = priority_tag_for(priority)
    assert name is not None, "priority 1 has no synthetic tag"
    return f"td-tag-{name}"


def synthetic_section_tag_id(name: str) -> str:
    return f"td-tag-section:{name}"


def priority_tag_for(priority: int) -> str | None:
    if priority == 4:
        return "p1"
    if priority == 3:
        return "p2"
    if priority == 2:
        return "p3"
    return None


def section_tag_for(name: str) -> str:
    return f"section:{name}"


# Item ---------------------------------------------------------------------


def item_to_cache_row(api_item: dict[str, Any]) -> dict[str, Any]:
    """Convert a Todoist item JSON object into a td_items row dict.

    Local-only fields (snoozed_until, archived) default to None/0. The caller
    that performs sync overlay is responsible for preserving local values.
    """
    td_id = api_item["id"]
    is_done = bool(api_item.get("checked"))
    state = "closed" if is_done else "open"
    project_td_id = api_item.get("project_id")
    project_id = project_cache_id(project_td_id) if project_td_id else None
    due = api_item.get("due")
    due_at = None
    if due:
        # Todoist supplies `date` as either YYYY-MM-DD or ISO datetime.
        due_at = due.get("datetime") or due.get("date")
    return {
        "id": item_cache_id(td_id),
        "td_id": td_id,
        "title": api_item.get("content") or "",
        "body": api_item.get("description") or "",
        "state": state,
        "closed_at": api_item.get("completed_at"),
        "due_at": due_at,
        "snoozed_until": None,
        "project_id": project_id,
        "priority": int(api_item.get("priority", 1)),
        "created_at": api_item["added_at"],
        "updated_at": api_item["updated_at"],
        "archived": 0,
    }


def item_to_add_command_args(
    item: Item,
    *,
    project_td_id: str | None,
    label_names: list[str],
) -> dict[str, Any]:
    args: dict[str, Any] = {"content": item.title, "description": item.body}
    if project_td_id is not None:
        args["project_id"] = project_td_id
    if label_names:
        args["labels"] = label_names
    if item.due_at is not None:
        args["due"] = {"date": item.due_at.date().isoformat()}
    return args


def item_to_update_command_args(
    item: Item,
    *,
    td_id: str,
    project_td_id: str | None,
    label_names: list[str] | None,
) -> dict[str, Any]:
    args: dict[str, Any] = {
        "id": td_id,
        "content": item.title,
        "description": item.body,
    }
    if project_td_id is not None:
        args["project_id"] = project_td_id
    if label_names is not None:
        args["labels"] = label_names
    if item.due_at is not None:
        args["due"] = {"date": item.due_at.date().isoformat()}
    return args


# Project ------------------------------------------------------------------


def project_to_cache_row(api_project: dict[str, Any]) -> dict[str, Any]:
    td_id = api_project["id"]
    parent_td_id = api_project.get("parent_id")
    # v1 projects carry `created_at`; items carry `added_at`. Accept either.
    created = api_project.get("created_at") or api_project["added_at"]
    return {
        "id": project_cache_id(td_id),
        "td_id": td_id,
        "name": api_project["name"],
        "parent_id": project_cache_id(parent_td_id) if parent_td_id else None,
        "archived": 1 if api_project.get("is_archived") else 0,
        "created_at": created,
        "updated_at": api_project.get("updated_at", created),
    }


# Label --------------------------------------------------------------------


def label_to_cache_row(api_label: dict[str, Any]) -> dict[str, Any]:
    td_id = api_label["id"]
    return {
        "id": label_cache_id(td_id),
        "td_id": td_id,
        "name": api_label["name"],
    }
