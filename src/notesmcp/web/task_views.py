"""JSON view models for the v3 Tasks and Today pages.

Both pages render a static shell and fill it from these endpoints, so a refresh only re-fetches
data. Everything is computed from SQL rows plus the in-memory relationship graph.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.errors import NotFoundError
from notesmcp.core.relationships import Graph, longest_waiting_chain, open_blockers

TASK_ROW_CAP = 2000


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _status(row: dict[str, Any], waiting: int, now: datetime) -> str:
    if row["done"]:
        return "done"
    due = _parse(row["due_at"])
    if due is not None and due < now.replace(hour=0, minute=0, second=0, microsecond=0):
        return "overdue"
    if waiting:
        return "waiting"
    return "open"


def _days_overdue(row: dict[str, Any], now: datetime) -> int:
    due = _parse(row["due_at"])
    if due is None:
        return 0
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return max(0, (start - due.replace(hour=0, minute=0, second=0, microsecond=0)).days)


async def _tag_names(agg: AggregatorService, ids: list[str]) -> dict[str, list[str]]:
    tags = {str(t["id"]): str(t["name"]) for t in await agg.cache.list_tag_rows()}
    by_item = await agg.cache.get_tag_ids_for_items(ids)
    return {i: sorted(tags[t] for t in by_item.get(i, ()) if t in tags) for i in ids}


def _task_row(
    row: dict[str, Any],
    *,
    graph: Graph,
    projects: dict[str, str],
    tags: dict[str, list[str]],
    now: datetime,
    priorities: dict[str, str],
) -> dict[str, Any]:
    item_id = str(row["id"])
    waiting = len(open_blockers(graph, item_id))
    holds_up = sum(1 for blocker, _ in graph.blocks if blocker == item_id)
    return {
        "id": item_id,
        "title": row["title"],
        "status": _status(row, waiting, now),
        "days_overdue": _days_overdue(row, now),
        "due_at": row["due_at"],
        "done": bool(row["done"]),
        "assigned_to_me": bool(row["assigned_to_me"]),
        "project_id": row["project_id"],
        "project": projects.get(str(row["project_id"])) if row["project_id"] else None,
        "source": row["source"],
        "ref": row["external_id"],
        "waiting_on": waiting,
        "holds_up": holds_up,
        "tags": tags.get(item_id, []),
        "priority": priorities.get(item_id),
        "updated_at": row["updated_at"],
    }


async def tasks_view(agg: AggregatorService, *, include_done: bool = False) -> dict[str, Any]:
    """Every task with the status, project and dependency facts the Tasks page groups by."""
    now = datetime.now(UTC)
    rows = await agg.cache.find_item_rows(
        is_task=True,
        done=None if include_done else False,
        limit=TASK_ROW_CAP,
        include_snoozed=True,
        order_by="due",
        order="asc",
    )
    graph = await agg.relationship_graph()
    projects = {str(p["id"]): str(p["name"]) for p in await agg.cache.list_project_rows()}
    tags = await _tag_names(agg, [str(r["id"]) for r in rows])
    priorities = await agg.cache.get_priorities([str(r["id"]) for r in rows])
    items = [
        _task_row(r, graph=graph, projects=projects, tags=tags, now=now, priorities=priorities)
        for r in rows
    ]
    counts: dict[str, int] = defaultdict(int)
    for it in items:
        counts["all"] += 1
        counts[it["status"]] += 1
        if it["due_at"] is None:
            counts["no_due"] += 1
        due = _parse(it["due_at"])
        if due is not None and due.date() == now.date() and not it["done"]:
            counts["due_today"] += 1
    done_total = await agg.cache.count_items(is_task=True, done=True, include_archived=False)
    return {
        "tasks": items,
        "counts": dict(counts),
        "done_total": done_total,
        "truncated": len(rows) >= TASK_ROW_CAP,
        "now": now.isoformat(),
    }


async def today_view(agg: AggregatorService) -> dict[str, Any]:
    """Everything the Today page shows, in one call."""
    now = datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_end = start + timedelta(days=8)
    graph = await agg.relationship_graph()
    projects = {str(p["id"]): str(p["name"]) for p in await agg.cache.list_project_rows()}

    open_rows = await agg.cache.find_item_rows(
        is_task=True, done=False, limit=NO_LIMIT, include_snoozed=True, order_by="due", order="asc"
    )
    tags = await _tag_names(agg, [str(r["id"]) for r in open_rows])
    priorities = await agg.cache.get_priorities([str(r["id"]) for r in open_rows])
    rows = [
        _task_row(r, graph=graph, projects=projects, tags=tags, now=now, priorities=priorities)
        for r in open_rows
    ]

    def due_between(row: dict[str, Any], lo: datetime, hi: datetime) -> bool:
        due = _parse(row["due_at"])
        return due is not None and lo <= due < hi

    act_now = [
        r
        for r in rows
        if r["status"] == "overdue" or due_between(r, start, start + timedelta(days=1))
    ]
    rest_of_week = [r for r in rows if due_between(r, start + timedelta(days=1), week_end)]

    chain = longest_waiting_chain(graph)
    holding_up = [{"id": n.id, "title": n.title, "done": n.done} for n in chain]

    week_start = start - timedelta(days=start.weekday())
    stats = await agg.stats(days=14)
    last_week_start = week_start - timedelta(days=7)

    async def completed_between(lo: datetime, hi: datetime) -> int:
        found = await agg.cache.find_item_rows(
            is_task=True, done_after=lo, limit=NO_LIMIT, include_archived=True
        )
        return sum(1 for r in found if (d := _parse(r["done_at"])) is not None and lo <= d < hi)

    by_project: dict[str, dict[str, int]] = defaultdict(
        lambda: {"open": 0, "overdue": 0, "waiting": 0, "done": 0}
    )
    for r in rows:
        key = r["project"] or "No project"
        by_project[key]["open"] += 1
        if r["status"] in ("overdue", "waiting"):
            by_project[key][r["status"]] += 1
    for pid, tally in (await agg.cache.tally_by("project_id")).items():
        name = projects.get(pid, "No project")
        by_project[name]["done"] += tally.done

    recent = await agg.recent_activity(limit=6)
    snoozed_back = await agg.cache.find_item_rows(
        snoozed_between=(start, start + timedelta(days=1)), include_snoozed=True, limit=10
    )
    return {
        "date": now.date().isoformat(),
        "act_now": act_now,
        "holding_up": holding_up,
        "rest_of_week": rest_of_week,
        "week": {
            "done": await completed_between(week_start, now + timedelta(days=1)),
            "done_last_week": await completed_between(last_week_start, week_start),
            "overdue": sum(1 for r in rows if r["status"] == "overdue"),
            "open": len(rows),
        },
        "by_project": [{"project": k, **v} for k, v in sorted(by_project.items())],
        "created_per_day": stats["created_per_day"],
        "done_per_day": stats["done_per_day"],
        "recent": [
            {
                "kind": e.kind,
                "item_id": str(e.item_id),
                "title": e.title,
                "at": e.occurred_at.isoformat(),
            }
            for e in recent
        ],
        "back_from_snooze": [
            {"id": str(r["id"]), "title": r["title"], "source": r["source"]} for r in snoozed_back
        ],
        "pinned_notes": await _pinned_notes(agg),
    }


async def _pinned_notes(agg: AggregatorService) -> list[dict[str, Any]]:
    ids = await agg.cache.list_pinned_ids()
    rows = {str(r["id"]): r for r in await agg.cache.get_item_rows_by_ids(ids)}
    return [
        {"id": i, "title": rows[i]["title"], "updated_at": rows[i]["updated_at"]}
        for i in ids
        if i in rows and not rows[i]["archived"]
    ]


async def nav_counts(agg: AggregatorService) -> dict[str, Any]:
    """Sidebar badges: open tasks, notes, items due today, live agents and source states."""
    now = datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tasks = await agg.cache.count_items(is_task=True, done=False, include_archived=False)
    notes = await agg.cache.count_items(is_task=False, include_archived=False)
    today_rows = await agg.cache.find_item_rows(
        is_task=True,
        done=False,
        due_before=start + timedelta(days=1),
        limit=NO_LIMIT,
    )
    sources = [
        {
            "name": c.name,
            "state": (
                "setup"
                if c.unconfigured
                else {"red": "failing", "amber": "stale", "green": "ok"}.get(c.health, "ok")
            ),
            "age_secs": c.last_sync_age_secs,
            "remote": c.is_remote,
        }
        for c in await agg.list_sources()
    ]
    return {
        "inbox": await agg.cache.count_unreviewed_changes(),
        "tasks": tasks,
        "notes": notes,
        "today": len(today_rows),
        "sources": sources,
        "sources_attention": sum(1 for s in sources if s["state"] in {"setup", "failing", "stale"}),
    }


async def graph_view(agg: AggregatorService) -> dict[str, Any]:
    """Every live item with its parent and status, plus dependency edges (Tree and Map pages)."""
    now = datetime.now(UTC)
    rows, edges = await agg.cache.load_relationship_rows()
    graph = await agg.relationship_graph()
    nodes = []
    for r in rows:
        item_id = str(r["id"])
        waiting = len(open_blockers(graph, item_id))
        status = "placeholder" if r["is_placeholder"] else _status(r, waiting, now)
        nodes.append(
            {
                "id": item_id,
                "title": r["title"],
                "status": status,
                "due_at": r["due_at"],
                "days_overdue": _days_overdue(r, now),
                "source": r["source"],
                "ref": r["external_id"],
                "parent_id": r["parent_item_id"],
                "waiting_on": waiting,
                "is_task": bool(r["is_task"]),
                "project_id": r["project_id"],
            }
        )
    return {"nodes": nodes, "blocks": [list(e) for e in edges]}


async def item_view(svc: Any, item_id: str) -> dict[str, Any]:
    """Everything the item page shows: item, rendered body, relationships, links, history.

    Single-backend deployments (``ItemService``) get the item, body and blockers only.
    """
    import json

    from notesmcp.core.ids import as_item_id
    from notesmcp.core.wikilinks import extract_wikilink_titles
    from notesmcp.operations.serialization import serialize_item, serialize_relationships
    from notesmcp.sources._remote_attachments import remote_attachments
    from notesmcp.web.markdown import render_markdown

    view = await svc.get_item(as_item_id(item_id))
    item = view.item
    now = datetime.now(UTC)
    row = {"done": item.done, "due_at": item.due_at.isoformat() if item.due_at else None}
    out: dict[str, Any] = {
        "item": serialize_item(item).model_dump(mode="json"),
        "project_name": view.project_name,
        "tag_names": list(view.tag_names),
        "external_url": "",
        "external_id": "",
        "source": "local",
        "meta": {},
        "last_changed": None,
        "links": {"outgoing": [], "incoming": []},
        "relationships": {
            "ancestors": [],
            "children": [],
            "progress_done": 0,
            "progress_total": 0,
            "waits_on": [],
            "holds_up": [],
        },
        "days_overdue": _days_overdue(row, now),
        "placeholder": False,
        "remote_attachments": [],
        "priority": None,
    }
    waiting = len(view.blockers)
    out["rendered_body"] = render_markdown(item.body, None)
    if isinstance(svc, AggregatorService):
        raw = await svc.cache.get_item_row(item_id) or {}
        wikilinks = await svc.resolve_titles(extract_wikilink_titles(item.body))
        out["rendered_body"] = render_markdown(item.body, wikilinks)
        if raw.get("raw_payload"):
            try:
                parsed = json.loads(str(raw["raw_payload"]))
                out["meta"] = parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                out["meta"] = {}
        latest = (await svc.cache.latest_changes([item_id])).get(item_id)
        if latest:
            out["last_changed"] = {
                "actor": latest["actor_label"],
                "op": latest["op"],
                "at": latest["at"],
            }
        graph = await svc.relationship_graph()
        waiting = len(open_blockers(graph, item_id))
        rels = serialize_relationships(await svc.item_relationships(item.id))
        out["relationships"] = rels.model_dump(mode="json")
        out["links"] = await svc.list_links(item_id)
        out["external_url"] = raw.get("external_url") or ""
        out["external_id"] = raw.get("external_id") or ""
        out["source"] = raw.get("source") or "local"
        out["placeholder"] = bool(raw.get("is_placeholder"))
        out["priority"] = (await svc.cache.get_priorities([item_id])).get(item_id)
        out["remote_attachments"] = remote_attachments(out["source"], out["meta"])
    out["status"] = "placeholder" if out["placeholder"] else _status(row, waiting, now)
    return out


async def project_view(agg: AggregatorService, project_id: str) -> dict[str, Any]:
    """One project's counts, the tasks holding it up, what is due next and its notes."""
    project = await agg.cache.get_project_row(project_id)
    if project is None:
        raise NotFoundError(f"project not found: {project_id}")
    now = datetime.now(UTC)
    rows = await agg.cache.find_item_rows(
        project_id=project_id, include_snoozed=True, limit=TASK_ROW_CAP, order_by="due", order="asc"
    )
    graph = await agg.relationship_graph()
    names = {project_id: str(project["name"])}
    tags = await _tag_names(agg, [str(r["id"]) for r in rows])
    priorities = await agg.cache.get_priorities([str(r["id"]) for r in rows])
    tasks = [
        _task_row(r, graph=graph, projects=names, tags=tags, now=now, priorities=priorities)
        for r in rows
        if r["is_task"]
    ]
    open_tasks = [t for t in tasks if not t["done"]]
    dated = sorted((t for t in open_tasks if t["due_at"]), key=lambda t: str(t["due_at"]))
    counts = {
        "done": sum(1 for t in tasks if t["done"]),
        "total": len(tasks),
        "overdue": sum(1 for t in open_tasks if t["status"] == "overdue"),
        "waiting": sum(1 for t in open_tasks if t["status"] == "waiting"),
    }
    updates = await agg.cache.list_project_updates(project_id, limit=20)
    target_at = await agg.cache.get_project_target(project_id)
    target = _parse(target_at)
    reported = next((u["health"] for u in updates if u["health"]), None)
    computed = "off_track" if counts["overdue"] else "at_risk" if counts["waiting"] else "on_track"
    return {
        "project": {
            "id": project_id,
            "name": project["name"],
            "archived": bool(project["archived"]),
        },
        "counts": counts,
        "target_at": target_at,
        "days_to_target": (target.date() - now.date()).days if target is not None else None,
        "health": reported or computed,
        "health_reported": reported is not None,
        "updates": updates,
        "burnup": _burnup(rows, now),
        "blocking": sorted(
            (t for t in open_tasks if t["holds_up"]), key=lambda t: -int(t["holds_up"])
        )[:5],
        "next_due": dated[:5],
        "tasks": open_tasks,
        "notes": [
            {"id": str(r["id"]), "title": r["title"], "updated_at": r["updated_at"]}
            for r in rows
            if not r["is_task"] and not r["archived"]
        ],
    }


def _burnup(rows: list[dict[str, Any]], now: datetime, weeks: int = 4) -> list[dict[str, Any]]:
    """Scope (tasks created by then) and done (tasks finished by then) at the end of each week."""
    tasks = [r for r in rows if r["is_task"]]
    points = []
    for back in range(weeks - 1, -1, -1):
        end = now - timedelta(days=7 * back)
        scope = sum(1 for r in tasks if (_parse(r["created_at"]) or now) <= end)
        done = sum(1 for r in tasks if r["done"] and (_parse(r["done_at"]) or now) <= end)
        points.append({"at": end.date().isoformat(), "scope": scope, "done": done})
    return points
