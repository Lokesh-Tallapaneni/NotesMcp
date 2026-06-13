"""REST JSON <-> cache-row mapping for the Azure DevOps adapter.

Pure functions. ID conventions:
- Item cache id:    f"az-item-{az_id}"
- Project cache id: f"az-project-{az_node_id}"
- Tag cache id:     f"az-tag-{name}"
"""

from __future__ import annotations

from typing import Any

from notesmcp.core.models import Item

# --- ID helpers ---


def item_cache_id(az_id: int) -> str:
    return f"az-item-{az_id}"


def project_cache_id(az_node_id: int) -> str:
    return f"az-project-{az_node_id}"


def tag_cache_id(name: str) -> str:
    return f"az-tag-{name}"


# --- Work item ---


def workitem_tag_names(wi: dict[str, Any]) -> list[str]:
    """Split System.Tags ('a; b; c') into a clean list."""
    raw = wi.get("fields", {}).get("System.Tags", "") or ""
    return [t.strip() for t in raw.split(";") if t.strip()]


def workitem_to_cache_row(wi: dict[str, Any], *, done_states: set[str]) -> dict[str, Any]:
    """Convert a work-item JSON object into an az_items cache row dict.

    Local-only fields (due_at, snoozed_until, archived) default to None/0;
    the caller (sync overlay) preserves existing local values.
    """
    az_id = int(wi["id"])
    fields = wi.get("fields", {})
    state = fields.get("System.State", "")
    done = state in done_states
    changed = fields.get("System.ChangedDate")
    return {
        "id": item_cache_id(az_id),
        "az_id": az_id,
        "title": fields.get("System.Title") or "",
        "body": fields.get("System.Description") or "",
        "state": state,
        "done": 1 if done else 0,
        "closed_at": changed if done else None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": None,  # resolved by the sync layer from AreaPath
        "created_at": fields.get("System.CreatedDate"),
        "updated_at": changed,
        "archived": 0,
    }


def item_to_create_patch(
    item: Item, *, tag_names: list[str], area_path: str | None
) -> list[dict[str, Any]]:
    """Build a JSON-Patch document for POST /wit/workitems/$Task."""
    ops: list[dict[str, Any]] = [
        {"op": "add", "path": "/fields/System.Title", "value": item.title},
        {"op": "add", "path": "/fields/System.Description", "value": item.body},
    ]
    if tag_names:
        ops.append(
            {
                "op": "add",
                "path": "/fields/System.Tags",
                "value": "; ".join(tag_names),
            }
        )
    if area_path is not None:
        ops.append(
            {
                "op": "add",
                "path": "/fields/System.AreaPath",
                "value": area_path,
            }
        )
    return ops


def item_to_update_patch(
    item: Item,
    *,
    tag_names: list[str],
    area_path: str | None,
    state: str | None,
) -> list[dict[str, Any]]:
    """Build a JSON-Patch document for PATCH /wit/workitems/{id}."""
    ops: list[dict[str, Any]] = [
        {"op": "add", "path": "/fields/System.Title", "value": item.title},
        {"op": "add", "path": "/fields/System.Description", "value": item.body},
        {
            "op": "add",
            "path": "/fields/System.Tags",
            "value": "; ".join(tag_names),
        },
    ]
    if area_path is not None:
        ops.append(
            {
                "op": "add",
                "path": "/fields/System.AreaPath",
                "value": area_path,
            }
        )
    if state is not None:
        ops.append(
            {
                "op": "add",
                "path": "/fields/System.State",
                "value": state,
            }
        )
    return ops


# --- Area classification node ---


def area_node_to_cache_row(
    node: dict[str, Any],
    *,
    az_path: str,
    parent_id: str | None,
    created_at: str,
    updated_at: str,
) -> dict[str, Any]:
    """Convert an area classification node into an az_projects cache row.

    `az_path` is the work-item-facing AreaPath string (backslash-separated,
    no leading slash, e.g. 'MyProject\\Backend'). Classification-node objects
    don't carry timestamps, so the caller supplies created_at/updated_at.
    """
    node_id = int(node["id"])
    return {
        "id": project_cache_id(node_id),
        "az_node_id": node_id,
        "az_path": az_path,
        "name": node["name"],
        "parent_id": parent_id,
        "archived": 0,
        "created_at": created_at,
        "updated_at": updated_at,
    }
