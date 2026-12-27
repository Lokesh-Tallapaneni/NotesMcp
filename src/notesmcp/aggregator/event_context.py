"""The events of the two logs (items' changes and record events) as webhooks and automations read
them: what the rules check, and the values a template sees.

One pass reads up to hundreds of changes, so every lookup (items, tags, priorities, projects,
comments, records) is batched over the whole pass. Items and records are read as they are now: a
run queued a moment after its change shows that moment's item, and a backtest over old changes
says so.
"""

from __future__ import annotations

import heapq
import itertools
import json
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from notesmcp.aggregator._row import row_assignee, row_ref
from notesmcp.aggregator.record_values import (
    blank_record,
    read_related,
    record_values,
    shown_change,
    shown_data,
    shown_diff,
)
from notesmcp.core.automation_events import TemplateValues, events_of_change, trigger_label
from notesmcp.core.change_log import RECORD_EVENT_OF_OP, actor_kind
from notesmcp.core.clock import LocalDay
from notesmcp.core.conditions import Facts, RecordFacts, Scope, holds, project_ids_of
from notesmcp.core.paths import item_page_url
from notesmcp.core.project_paths import project_path
from notesmcp.core.wikilinks import plain_title

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings

Row = Mapping[str, Any]
Classify = Callable[[str, str, Mapping[str, Any] | None], frozenset[str]]
# The item fields a blank item fills with empty text (see core.automation_events).
_ITEM_TEXT_FIELDS: Final = (
    "id", "title", "ref", "url", "kind", "project", "due", "due_text", "assignee", "priority",
    "body", "source", "source_url",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class EventContext:
    """One event of one change: its trigger, the item or record it is about, what the rules check
    (``facts``) and the template values. ``change_id`` is its row in its own log."""

    change_id: int
    event: str
    item_id: str | None
    project_id: str | None
    values: TemplateValues
    facts: Facts
    record_id: str | None = None
    # The item as this pass read it (None once deleted), or the record event's own row.
    row: Row | None = None


def blank_item() -> dict[str, Any]:
    """An item with every field a real one has, empty: what a record's event shows as its item,
    so a template or a channel written for both kinds of event renders for each."""
    return {**dict.fromkeys(_ITEM_TEXT_FIELDS, ""), "done": False, "project_id": None, "tags": []}


def server_url(settings: Settings) -> str:
    """This server's address for links in a message: the public one where it has one."""
    if settings.public_url:
        return settings.public_url.rstrip("/")
    # A server listening on every address has no address of its own: name this computer.
    host = "127.0.0.1" if settings.web_host in {"0.0.0.0", "::", ""} else settings.web_host
    return f"http://{host}:{settings.web_port}"


def _text(when: object, day: LocalDay) -> str:
    if not when:
        return ""
    try:
        moment = datetime.fromisoformat(str(when))
        local = moment.astimezone(day.zone) if moment.tzinfo else moment
    except (ValueError, OverflowError):  # the last or first day of the calendar has no day here
        return str(when)
    return local.strftime("%a %d %b %H:%M")


def _pairs(diff: Mapping[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (diff or {}).items() if not k.startswith("__")}


def _change(pairs: Mapping[str, Any]) -> dict[str, Any]:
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
    day: LocalDay,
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
        "due_text": _text(row["due_at"], day),
        "assignee": row_assignee(dict(row)) or "",
        "priority": priority or "",
        "body": str(row["body"] or ""),
        "source": str(row["source"]),
        "source_url": row["external_url"] or "",
    }


async def contexts_for(
    cache: UnifiedCache,
    changes: Sequence[Row],
    records: Sequence[Row] = (),
    *,
    wanted: Collection[str],
    day: LocalDay,
    base: str = "",
    classify: Classify = events_of_change,
) -> list[EventContext]:
    """Every event of ``changes`` (the change log's rows) and ``records`` (the record event log's)
    among the ``wanted`` triggers, each log in its order and the two merged by time. ``base`` is
    this server's address, for the links in a message; ``classify`` names an item change's events
    (webhooks and automations differ on a new assignee)."""
    items = await _item_contexts(cache, changes, frozenset(wanted), day, base, classify)
    kept = [r for r in records if RECORD_EVENT_OF_OP.get(str(r["op"])) in wanted]
    about_records = await _record_contexts(cache, kept, day, base)
    return list(heapq.merge(items, about_records, key=lambda c: str(c.values["event"]["at"])))


def in_time_order(
    changes: list[dict[str, Any]], records: list[dict[str, Any]], *, limit: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The two pages cut so that nothing kept happened after a row not read yet: when a page is
    full, the other keeps only what is no later than its latest row (an item's row is dated again
    when the same request edits it more), and the rest waits for the next pass. A full page is
    kept whole (the earlier-ending one of two), so a pass always moves on."""
    full = [
        (max(str(row["at"]) for row in page), page)
        for page in (changes, records)
        if len(page) >= limit
    ]
    if not full:
        return changes, records
    end, whole = min(full, key=lambda ended: ended[0])
    other = records if whole is changes else changes
    kept = list(itertools.takewhile(lambda row: str(row["at"]) <= end, other))
    return (changes, kept) if whole is changes else (kept, records)


async def read_logs(
    cache: UnifiedCache, after: int, records_after: int | None, *, limit: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The next rows of the change log and of the record event log (``records_after`` None: not
    read) for one reader, as both stood at one moment: a row written between the two reads waits
    for the next pass, so it is not taken before an earlier one of the other log."""
    if records_after is None:
        return await cache.list_changes_after(after, limit=limit), []
    end, records_end = await cache.records.get_log_ends()
    changes = await cache.list_changes_after(after, limit=limit)
    records = await cache.records.list_record_events_after(records_after, limit=limit)
    return in_time_order(
        [c for c in changes if int(c["id"]) <= end],
        [r for r in records if int(r["id"]) <= records_end],
        limit=limit,
    )


async def matching_contexts(
    cache: UnifiedCache,
    conditions: Mapping[str, Any],
    contexts: list[EventContext],
    *,
    day: LocalDay,
) -> list[EventContext]:
    """The ``contexts`` that meet the joined ``conditions``: the one check webhooks and
    automations share."""
    if not contexts or not conditions.get("groups"):
        return contexts
    scope = Scope(
        day,
        await cache.list_project_descendants(project_ids_of(conditions)),
        await cache.get_my_name(),
    )
    return [c for c in contexts if holds(conditions, c.facts, scope)]


def _event_values(event: str, at: str, day: LocalDay) -> dict[str, Any]:
    return {"name": event, "label": trigger_label(event), "at": at, "at_text": _text(at, day)}


async def _item_contexts(
    cache: UnifiedCache,
    changes: Sequence[Row],
    wanted: frozenset[str],
    day: LocalDay,
    base: str,
    classify: Classify,
) -> list[EventContext]:
    found: list[tuple[Row, str, dict[str, Any] | None]] = []
    for change in changes:
        diff = json.loads(change["diff"]) if change.get("diff") else None
        for event in sorted(classify(str(change["item_id"]), str(change["op"]), diff)):
            if event in wanted:
                found.append((change, event, diff))
    if not found:
        return []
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
            day=day,
        )
        who, pairs = _who(change), _pairs(diff)
        values: TemplateValues = {
            "event": _event_values(event, str(change["at"]), day),
            "who": who,
            "item": item,
            "record": blank_record(),
            "change": _change(pairs),
            "server": {"url": base},
        }
        if event == "comment.created":
            values["comment"] = {"body": comments.get((item_id, str(change["at"])), "")}
        facts = Facts(event, who, pairs, item=_item_facts(item) if item_id in rows else None)
        out.append(EventContext(int(change["id"]), event, item_id, item.get("project_id"), values,
                                facts, row=rows.get(item_id)))  # fmt: skip
    return out


def _item_facts(item: Mapping[str, Any]) -> dict[str, Any]:
    """What the rules read of an item, by the names in ``core.rule_fields``."""
    names = ("title", "tags", "kind", "source", "assignee", "priority", "done", "due")
    return {"project": item["project_id"], **{name: item[name] for name in names}}


async def _record_contexts(
    cache: UnifiedCache, rows: Sequence[Row], day: LocalDay, base: str
) -> list[EventContext]:
    if not rows:
        return []
    related = await read_related(cache, rows)
    projects = {str(p["id"]): p for p in await cache.list_project_rows()}
    out: list[EventContext] = []
    for row in rows:
        event = RECORD_EVENT_OF_OP[str(row["op"])]
        type_id, project_id = str(row["type_id"]), str(row["project_id"])
        definition = related.definitions.get(type_id)
        path = project_path(project_id, projects) if project_id in projects else ""
        shown = record_values(row, related, project=path, base=base)
        # Only an edit changes values: a new record's log entry lists every one of them.
        changes = shown_diff(row["diff"], definition) if event == "record.updated" else {}
        who = {"name": "You" if row["actor_kind"] == "person" else str(row["actor"]),
               "kind": str(row["actor_kind"])}  # fmt: skip
        values: TemplateValues = {
            "event": _event_values(event, str(row["at"]), day),
            "who": who,
            "item": blank_item(),
            "record": shown,
            "change": _change(shown_change(changes, definition, related)),
            "server": {"url": base},
        }
        facts = Facts(
            event,
            who,
            changes,
            record=RecordFacts(
                type_id,
                project_id,
                shown["title"],
                row["archived"],
                shown_data(row["data"], definition),
                definition,
            ),
        )
        out.append(EventContext(int(row["id"]), event, None, project_id, values, facts,
                                record_id=str(row["record_id"]), row=row))  # fmt: skip
    return out


def _who(change: Mapping[str, Any]) -> dict[str, str]:
    """Who made the change, named as the web names them (``NM.actorName``): the owner is "You",
    the server's housekeeping "NotesMCP", an agent or a sync keeps its label."""
    kind = actor_kind(change)
    name = {"person": "You", "system": "NotesMCP"}.get(kind) or str(change["actor_label"])
    return {"name": name, "kind": kind}


__all__ = [
    "EventContext",
    "blank_item",
    "contexts_for",
    "in_time_order",
    "matching_contexts",
    "read_logs",
    "server_url",
]
