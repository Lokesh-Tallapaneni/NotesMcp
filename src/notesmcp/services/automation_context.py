"""The values an automation's templates see for each event, built from change-log rows.

One pass reads up to hundreds of changes, so every lookup (items, tags, priorities, projects,
comments) is batched over the whole pass. Items are read as they are now: a run queued a moment
after its change shows that moment's item, and a backtest over old changes says so.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.automation_events import TemplateValues, events_of_change, trigger_label
from notesmcp.core.change_log import actor_kind
from notesmcp.core.paths import item_page_url
from notesmcp.core.wikilinks import plain_title
from notesmcp.services._shared import project_path, row_assignee, row_ref


@dataclass(frozen=True, slots=True)
class EventContext:
    """One event of one change: its trigger, the item it is about and the template values."""

    change_id: int
    event: str
    item_id: str | None
    project_id: str | None
    values: TemplateValues


def server_url(agg: AggregatorService) -> str:
    """This server's address for links in a message: the public one where it has one."""
    settings = agg.settings
    if settings.public_url:
        return settings.public_url.rstrip("/")
    # A server listening on every address has no address of its own: name this computer.
    host = "127.0.0.1" if settings.web_host in {"0.0.0.0", "::", ""} else settings.web_host
    return f"http://{host}:{settings.web_port}"


def _text(when: object, agg: AggregatorService) -> str:
    if not when:
        return ""
    try:
        moment = datetime.fromisoformat(str(when))
    except ValueError:
        return str(when)
    zone = agg.local_day.zone
    local = moment.astimezone(zone) if moment.tzinfo else moment
    return local.strftime("%a %d %b %H:%M")


def _change(diff: Mapping[str, Any] | None) -> dict[str, Any]:
    pairs = {k: v for k, v in (diff or {}).items() if not k.startswith("__")}
    return {
        "fields": sorted(pairs),
        "before": {k: v[0] for k, v in pairs.items()},
        "after": {k: v[1] for k, v in pairs.items()},
    }


def _item(
    item_id: str,
    row: Mapping[str, Any] | None,
    *,
    tags: Sequence[str],
    priority: str | None,
    projects: Mapping[str, Mapping[str, Any]],
    base: str,
    agg: AggregatorService,
) -> dict[str, Any]:
    if row is None:  # deleted for good: only what the change log still knows
        return {"id": item_id, "title": "(a deleted item)", "url": "", "tags": []}
    project_id = row["project_id"]
    return {
        "id": item_id,
        "title": plain_title(str(row["title"] or "")) or "(untitled)",
        "ref": row_ref(row) or "",
        "url": base + item_page_url(item_id),
        "kind": "task" if row["is_task"] else "note",
        "done": bool(row["done"]),
        "project_id": project_id,
        "project": project_path(project_id, projects) if project_id in projects else "",
        "tags": list(tags),
        "due": row["due_at"] or "",
        "due_text": _text(row["due_at"], agg),
        "assignee": row_assignee(dict(row)) or "",
        "priority": priority or "",
        "body": str(row["body"] or ""),
        "source": str(row["source"]),
        "source_url": row["external_url"] or "",
    }


async def contexts_for(
    agg: AggregatorService, changes: Sequence[Mapping[str, Any]], *, wanted: Iterable[str]
) -> list[EventContext]:
    """Every event of ``changes`` among the ``wanted`` triggers, in log order, with its values."""
    wanted = frozenset(wanted)
    found: list[tuple[Mapping[str, Any], str, dict[str, Any] | None]] = []
    for change in changes:
        diff = json.loads(change["diff"]) if change.get("diff") else None
        for event in sorted(events_of_change(str(change["item_id"]), str(change["op"]), diff)):
            if event in wanted:
                found.append((change, event, diff))
    if not found:
        return []
    cache = agg.cache
    ids = sorted({str(c["item_id"]) for c, _, _ in found})
    rows = {str(r["id"]): r for r in await cache.get_item_rows_by_ids(ids)}
    tags = await cache.get_tag_names_for_items(ids)
    priorities = await cache.get_priorities(ids)
    projects = {str(p["id"]): p for p in await cache.list_project_rows()}
    # The comment each event is about: the newest at or before its change, not the item's newest
    # now (a later comment, or a backtest over old events, would show the wrong one). A synced
    # item's comments are kept by its source, so theirs read empty.
    comments: dict[tuple[str, str], str] = {}
    for item_id, at in {(str(c["item_id"]), str(c["at"])) for c, e, _ in found
                        if e == "comment.created"}:  # fmt: skip
        then = await cache.list_kept_comments("item", item_id, limit=1, before=(at, "\uffff"))
        comments[(item_id, at)] = then[0].body if then else ""
    base = server_url(agg)
    out: list[EventContext] = []
    for change, event, diff in found:
        item_id = str(change["item_id"])
        item = _item(
            item_id,
            rows.get(item_id),
            tags=tags.get(item_id, []),
            priority=priorities.get(item_id),
            projects=projects,
            base=base,
            agg=agg,
        )
        values: TemplateValues = {
            "event": {
                "name": event,
                "label": trigger_label(event),
                "at": change["at"],
                "at_text": _text(change["at"], agg),
            },
            "who": _who(change),
            "item": item,
            "change": _change(diff),
            "server": {"url": base},
        }
        if event == "comment.created":
            values["comment"] = {"body": comments.get((item_id, str(change["at"])), "")}
        out.append(EventContext(int(change["id"]), event, item_id, item.get("project_id"), values))
    return out


def _who(change: Mapping[str, Any]) -> dict[str, str]:
    """Who made the change, named as the web names them (``NM.actorName``): the owner is "You",
    the server's housekeeping "NotesMCP", an agent or a sync keeps its label."""
    kind = actor_kind(change)
    name = {"person": "You", "system": "NotesMCP"}.get(kind) or str(change["actor_label"])
    return {"name": name, "kind": kind}


__all__ = ["EventContext", "contexts_for", "server_url"]
