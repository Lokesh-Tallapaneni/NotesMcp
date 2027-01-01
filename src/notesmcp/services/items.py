"""Item page read model: item, rendered body, relationships, links, history."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.change_log import actor_kind
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import as_item_id
from notesmcp.core.models import Item, validate_assignee
from notesmcp.core.recurrence import parse_rule
from notesmcp.core.relationships import ItemRelationships
from notesmcp.core.views import ItemView
from notesmcp.core.wikilinks import extract_wikilink_titles, normalize_title
from notesmcp.services._shared import (
    days_overdue,
    task_status,
)
from notesmcp.services.changes import latest_changes
from notesmcp.services.markdown import item_numbers_in, render_markdown_off_loop
from notesmcp.services.pagination import Page, clip_limit, paged_window, query_fingerprint
from notesmcp.services.recurrence import remote_repeat
from notesmcp.sources._remote_attachments import remote_attachments


async def item_exists(svc: AggregatorService, item_id: str) -> bool:
    """Whether ``item_id`` names an item the item page can show (archived ones included)."""
    try:
        await svc.get_item(as_item_id(item_id))
    except NotFoundError:
        return False
    return True


class Planning(TypedDict):
    """The planning an item carries beside its fields: each is null when not set."""

    priority: str | None
    repeat: dict[str, Any] | None
    plan: dict[str, object] | None


async def planning_among(svc: AggregatorService, ids: Iterable[str]) -> dict[str, Planning]:
    """Priority, repeat rule and plan of each of ``ids``, read once for the whole list."""
    wanted = list(dict.fromkeys(ids))
    priorities = await svc.cache.get_priorities(wanted)
    rules = await svc.cache.get_recurrences(wanted)
    plans = await svc.cache.get_plans(wanted)
    return {
        item_id: {
            "priority": priorities.get(item_id),
            "repeat": {"rule": rules[item_id], "label": parse_rule(rules[item_id]).label()}
            if item_id in rules
            else None,
            "plan": plans.get(item_id),
        }
        for item_id in wanted
    }


class LastChange(TypedDict):
    actor: str
    actor_kind: str
    op: str
    at: str


@dataclass(frozen=True, slots=True)
class ItemDetail:
    """What every read of one item starts from: the item, its relationships, its last change."""

    view: ItemView
    relationships: ItemRelationships
    last_changed: LastChange | None


async def item_detail(svc: AggregatorService, item_id: str) -> ItemDetail:
    """One item for ``GET /items/{id}`` and the item page alike."""
    view = await svc.get_item(as_item_id(item_id))
    key = str(view.item.id)
    latest = (await latest_changes(svc, [key])).get(key)
    last_changed: LastChange | None = None
    if latest is not None:
        last_changed = {
            "actor": str(latest["actor_label"]),
            "actor_kind": actor_kind(latest),
            "op": str(latest["op"]),
            "at": str(latest["at"]),
        }
    return ItemDetail(
        view=view,
        relationships=await svc.item_relationships(view.item.id),
        last_changed=last_changed,
    )


def _source_record(raw: Mapping[str, Any]) -> dict[str, Any]:
    """The source's own record of an item.

    It stays on the server, as in an export: only what is read from it (a repeat rule,
    attachments) is answered.
    """
    try:
        parsed = json.loads(str(raw.get("raw_payload") or "{}"))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def source_files(svc: AggregatorService, item_id: str) -> list[dict[str, Any]]:
    """The files a synced item's source says are attached to it."""
    raw = await svc.cache.get_item_row(item_id) or {}
    return remote_attachments(str(raw.get("source") or "local"), _source_record(raw))


_LINKS_SHOWN = 20


class LinkedItem(TypedDict):
    id: str
    title: str
    link_type: str


class ItemLinks(TypedDict):
    outgoing: list[LinkedItem]
    outgoing_total: int
    incoming: list[LinkedItem]
    incoming_total: int
    unresolved: list[str]


async def item_links(svc: AggregatorService, item: Item) -> ItemLinks:
    """An item's links as short rows, and the ``[[Title]]`` links that open nothing yet."""
    links = await svc.list_links(str(item.id))
    titles = await asyncio.to_thread(extract_wikilink_titles, item.body)
    resolved = await svc.resolve_wikilinks(str(item.id), titles)
    unresolved = [t for t in titles if len(resolved[normalize_title(t)]) != 1]

    def rows(side: str) -> list[LinkedItem]:
        return [
            {
                "id": str(row["item_id"]),
                "title": str(row["item_title"] or ""),
                "link_type": str(row["link_type"]),
            }
            for row in links[side][:_LINKS_SHOWN]
        ]

    return {
        "outgoing": rows("outgoing"),
        "outgoing_total": len(links["outgoing"]),
        "incoming": rows("incoming"),
        "incoming_total": len(links["incoming"]),
        "unresolved": unresolved[:_LINKS_SHOWN],
    }


class MentionedIn(TypedDict):
    """An item whose text names this one without linking it."""

    id: str
    title: str
    is_task: bool
    done: bool


class ItemPage(Planning):
    """Everything the item page shows; ``item`` and ``relationships`` are domain objects."""

    item: Item
    relationships: ItemRelationships
    project_name: str | None
    tag_names: list[str]
    external_url: str
    external_id: str
    source: str
    placeholder: bool
    status: str
    days_overdue: int
    last_changed: LastChange | None
    created_by: dict[str, Any] | None
    links: dict[str, list[dict[str, Any]]]
    mentioned_in: list[MentionedIn]
    remote_attachments: list[dict[str, Any]]
    rendered_body: str
    # Quoted numbers ("#12") that are real items, to their ids: the phone renders the body itself.
    item_refs: dict[str, str]
    # Each [[Title]] in the body that names one item, by lower-cased title, to its id.
    wikilinks: dict[str, str]


async def item_view(svc: AggregatorService, item_id: str) -> ItemPage:
    """Everything the item page shows: item, rendered body, relationships, links, history.

    ``item`` and ``relationships`` are domain objects; the route shapes them for the wire.
    """
    detail = await item_detail(svc, item_id)
    view = detail.view
    item = view.item
    now = svc.local_day.now()
    row = {"done": item.done, "due_at": item.due_at.isoformat() if item.due_at else None}
    raw = await svc.cache.get_item_row(item_id) or {}
    wikilinks = await svc.resolve_wikilinks(
        item_id, await asyncio.to_thread(extract_wikilink_titles, item.body)
    )
    provider = _source_record(raw)
    relationships = detail.relationships
    source = str(raw.get("source") or "local")
    placeholder = bool(raw.get("is_placeholder"))
    planning = (await planning_among(svc, [item_id]))[item_id]
    mentioned_in: list[MentionedIn] = [
        {
            "id": str(r["id"]),
            "title": r["title"],
            "is_task": bool(r["is_task"]),
            "done": bool(r["done"]),
        }
        for r in await svc.cache.find_unlinked_mentions(item_id, item.title)
    ]
    numbers = await svc.cache.find_item_ids_by_number(item_numbers_in(item.body))
    waiting = len(relationships.waits_on)
    return {
        "item": item,
        "relationships": relationships,
        "project_name": view.project_name,
        "tag_names": list(view.tag_names),
        "external_url": str(raw.get("external_url") or ""),
        "external_id": str(raw.get("external_id") or ""),
        "source": source,
        "placeholder": placeholder,
        "status": "placeholder" if placeholder else task_status(row, waiting, now),
        "days_overdue": days_overdue(row, now),
        "last_changed": detail.last_changed,
        "created_by": (await svc.cache.get_creators_by_ids([item_id])).get(item_id),
        "links": await svc.list_links(item_id),
        "mentioned_in": mentioned_in,
        "priority": planning["priority"],
        "repeat": planning["repeat"] or remote_repeat(source, provider),
        "plan": planning["plan"],
        "remote_attachments": remote_attachments(source, provider),
        "rendered_body": await render_markdown_off_loop(
            item.body, wikilinks, numbers=numbers, heading_ids=True
        ),
        "item_refs": {f"#{n}": quoted for n, quoted in numbers.items()},
        "wikilinks": {title: ids[0] for title, ids in wikilinks.items() if len(ids) == 1},
    }


async def my_name(agg: AggregatorService) -> dict[str, str]:
    """The owner's name that "assigned to me" matches on local items ("" when not set)."""
    return {"name": await agg.cache.get_my_name()}


async def set_my_name(agg: AggregatorService, name: object) -> dict[str, str]:
    """Store the owner's name (trimmed, at most 100 characters; empty clears it)."""
    clean = validate_assignee(name, "name") or ""
    await agg.cache.set_my_name(clean)
    return {"name": clean}


async def page_links(
    agg: AggregatorService, item_id: str, *, limit: int, cursor: str | None
) -> Page[dict[str, Any]]:
    """Links touching an item, outgoing then incoming (each row says which), a page at a time."""
    size = clip_limit(limit)  # a bad limit is refused before the item is looked up
    payload = await agg.list_links(item_id)
    rows = [{**row, "direction": "outgoing"} for row in payload.get("outgoing", [])] + [
        {**row, "direction": "incoming"} for row in payload.get("incoming", [])
    ]
    return paged_window(rows, cursor, size, query_fingerprint("links", item_id))
