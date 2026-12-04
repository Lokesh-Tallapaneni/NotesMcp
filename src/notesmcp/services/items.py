"""Item page read model: item, rendered body, relationships, links, history."""

from __future__ import annotations

import asyncio
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.recurrence import parse_rule
from notesmcp.services._shared import (
    days_overdue,
    task_status,
)
from notesmcp.services.changes import latest_changes
from notesmcp.services.inbox import actor_kind
from notesmcp.services.pins import pinned_among
from notesmcp.services.types import WriteService


async def item_exists(svc: WriteService, item_id: str) -> bool:
    """Whether ``item_id`` names an item the item page can show (archived ones included)."""
    from notesmcp.core.errors import NotFoundError
    from notesmcp.core.ids import as_item_id

    try:
        await svc.get_item(as_item_id(item_id))
    except NotFoundError:
        return False
    return True


MAX_AUTHOR_IDS = 200


async def item_authors(svc: WriteService, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Who created each of up to 200 items; empty without the aggregator's change log."""
    from notesmcp.core.errors import ValidationError

    if len(ids) > MAX_AUTHOR_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_AUTHOR_IDS} items at a time")
    if not isinstance(svc, AggregatorService):
        return {}
    return await svc.cache.creators(ids)


async def item_view(svc: WriteService, item_id: str) -> dict[str, Any]:
    """Everything the item page shows: item, rendered body, relationships, links, history.

    Single-backend deployments (``ItemService``) get the item, body and blockers only.
    """
    import json

    from notesmcp.core.ids import as_item_id
    from notesmcp.core.wikilinks import extract_wikilink_titles
    from notesmcp.operations.serialization import serialize_item, serialize_relationships
    from notesmcp.services.markdown import render_markdown
    from notesmcp.sources._remote_attachments import remote_attachments

    view = await svc.get_item(as_item_id(item_id))
    item = view.item
    now = svc.local_day.now()
    row = {"done": item.done, "due_at": item.due_at.isoformat() if item.due_at else None}
    out: dict[str, Any] = {
        "item": serialize_item(
            item, pinned_at=(await pinned_among(svc, [str(item.id)])).get(str(item.id))
        ).model_dump(mode="json"),
        "project_name": view.project_name,
        "tag_names": list(view.tag_names),
        "external_url": "",
        "external_id": "",
        "source": "local",
        "meta": {},
        "last_changed": None,
        "links": {"outgoing": [], "incoming": []},
        "relationships": {
            "item_id": str(item.id),
            "ancestors": [],
            "children": [],
            "progress_done": 0,
            "progress_total": 0,
            "progress_overdue": 0,
            "waits_on": [],
            "holds_up": [],
            "root_blockers": [],
            "is_blocked": False,
        },
        "days_overdue": days_overdue(row, now),
        "placeholder": False,
        "remote_attachments": [],
        "priority": None,
        "repeat": None,
        "plan": None,
        "mentioned_in": [],
        "created_by": None,
    }
    waiting = len(view.blockers)
    wikilinks = None
    if isinstance(svc, AggregatorService):
        raw = await svc.cache.get_item_row(item_id) or {}
        wikilinks = await svc.resolve_titles(
            await asyncio.to_thread(extract_wikilink_titles, item.body)
        )
        if raw.get("raw_payload"):
            try:
                parsed = json.loads(str(raw["raw_payload"]))
                out["meta"] = parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                out["meta"] = {}
        latest = (await latest_changes(svc, [item_id])).get(item_id)
        if latest:
            out["last_changed"] = {
                "actor": latest["actor_label"],
                "actor_kind": actor_kind(latest),
                "op": latest["op"],
                "at": latest["at"],
            }
        relationships = await svc.item_relationships(item.id)
        waiting = len(relationships.waits_on)
        rels = serialize_relationships(relationships, now=now)
        out["relationships"] = rels.model_dump(mode="json")
        out["links"] = await svc.list_links(item_id)
        out["external_url"] = raw.get("external_url") or ""
        out["external_id"] = raw.get("external_id") or ""
        out["source"] = raw.get("source") or "local"
        out["placeholder"] = bool(raw.get("is_placeholder"))
        out["priority"] = (await svc.cache.get_priorities([item_id])).get(item_id)
        repeat = (await svc.cache.get_recurrences([item_id])).get(item_id)
        out["plan"] = (await svc.cache.get_plans([item_id])).get(item_id)
        out["mentioned_in"] = [
            {"id": str(r["id"]), "title": r["title"], "is_task": bool(r["is_task"])}
            for r in await svc.cache.find_unlinked_mentions(item_id, item.title)
        ]
        author = (await svc.cache.creators([item_id])).get(item_id)
        out["created_by"] = author
        out["repeat"] = {"rule": repeat, "label": parse_rule(repeat).label()} if repeat else None
        if not repeat and out["source"] == "todoist":
            # Todoist repeats a task itself (completing it moves the date), so show what it says.
            due = (out.get("meta") or {}).get("due") or {}
            if due.get("is_recurring") and due.get("string"):
                out["repeat"] = {"rule": None, "label": str(due["string"]), "managed_by": "todoist"}
        out["remote_attachments"] = remote_attachments(out["source"], out["meta"])
    out["rendered_body"] = render_markdown(item.body, wikilinks)
    out["status"] = "placeholder" if out["placeholder"] else task_status(row, waiting, now)
    return out


async def my_name(agg: AggregatorService) -> dict[str, str]:
    """The owner's name that "assigned to me" matches on local items ("" when not set)."""
    return {"name": await agg.cache.get_my_name()}


async def set_my_name(agg: AggregatorService, name: object) -> dict[str, str]:
    """Store the owner's name (trimmed, at most 100 characters; empty clears it)."""
    from notesmcp.core.models import validate_assignee

    clean = validate_assignee(name, "name") or ""
    await agg.cache.set_my_name(clean)
    return {"name": clean}


async def recent_assignees(agg: AggregatorService) -> dict[str, list[str]]:
    """Names given to local items lately, newest first, for the assignee field's suggestions."""
    return {"assignees": await agg.cache.recent_assignees(limit=20)}
