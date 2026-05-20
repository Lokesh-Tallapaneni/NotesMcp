"""Notion JSON <-> cache-row mapping for the Notion adapter. Pure functions."""

from __future__ import annotations

from typing import Any

from notesmcp.core.models import Item


def page_cache_id(nt_id: str) -> str:
    return f"nt-page-{nt_id}"


def project_cache_id(name: str) -> str:
    return f"nt-project-{name}"


def tag_cache_id(name: str) -> str:
    return f"nt-tag-{name}"


def _plain_text(prop: dict[str, Any], key: str) -> str:
    """Concatenate plain_text of a title or rich_text property value."""
    runs = prop.get(key) or []
    parts: list[str] = []
    for run in runs:
        txt = run.get("plain_text")
        if txt is None:
            txt = run.get("text", {}).get("content", "")
        parts.append(txt)
    return "".join(parts)


def _rich_text(content: str) -> list[dict[str, Any]]:
    if not content:
        return []
    return [{"type": "text", "text": {"content": content}}]


def page_to_cache_row(page: dict[str, Any], *, title_prop: str) -> dict[str, Any]:
    """Convert a Notion page object into an nt_items cache row dict.

    Local-only fields (snoozed_until) default to None; the caller preserves them.
    """
    nt_id = page["id"]
    props = page.get("properties", {})
    title = _plain_text(props.get(title_prop, {}), "title")
    body = _plain_text(props.get("Body", {}), "rich_text")
    done = bool(props.get("Done", {}).get("checkbox"))
    due = props.get("Due", {}).get("date")
    due_at = due.get("start") if due else None
    last_edited = page.get("last_edited_time")
    return {
        "id": page_cache_id(nt_id),
        "nt_id": nt_id,
        "title": title,
        "body": body,
        "done": 1 if done else 0,
        "done_at": last_edited if done else None,
        "due_at": due_at,
        "snoozed_until": None,
        "project_id": None,  # resolved by the sync layer
        "created_at": page.get("created_time"),
        "updated_at": last_edited,
        "archived": 1 if page.get("archived") else 0,
    }


def page_project_name(page: dict[str, Any]) -> str | None:
    sel = page.get("properties", {}).get("Project", {}).get("select")
    return sel.get("name") if sel else None


def page_tag_names(page: dict[str, Any]) -> list[str]:
    ms = page.get("properties", {}).get("Tags", {}).get("multi_select") or []
    return [opt["name"] for opt in ms]


def item_to_properties(
    item: Item,
    *,
    title_prop: str,
    project_name: str | None,
    tag_names: list[str],
) -> dict[str, Any]:
    """Build the Notion `properties` object for create/update of a page."""
    props: dict[str, Any] = {
        title_prop: {"title": _rich_text(item.title)},
        "Body": {"rich_text": _rich_text(item.body)},
        "Done": {"checkbox": item.done},
        "Tags": {"multi_select": [{"name": n} for n in tag_names]},
        "Project": (
            {"select": {"name": project_name}}
            if project_name is not None
            else {"select": None}
        ),
        "Due": (
            {"date": {"start": item.due_at.date().isoformat()}}
            if item.due_at is not None
            else {"date": None}
        ),
    }
    return props
