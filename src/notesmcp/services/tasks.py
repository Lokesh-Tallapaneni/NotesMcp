"""Tasks read model for the Tasks page."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.errors import ValidationError
from notesmcp.core.relationships import open_blockers
from notesmcp.services._shared import (
    TASK_ROW_CAP,
    days_overdue,
    parse_time,
    tag_names,
    task_row,
    task_status,
)
from notesmcp.services.pagination import (
    clip_limit,
    item_cursor,
    query_fingerprint,
    read_item_cursor,
)

MAX_STATUS_IDS = 100
MAX_QUERY_LEN = 200
# The most rows one tasks/view page returns (and its default page size).
TASKS_PAGE_MAX = TASK_ROW_CAP


async def tasks_view(
    agg: AggregatorService,
    *,
    include_done: bool = False,
    limit: int = TASKS_PAGE_MAX,
    cursor: str | None = None,
    assignee: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """One page of tasks (due first, then id) with the facts the Tasks page groups by.

    ``total`` counts every matching task; ``next_cursor`` continues after the last row shown (null
    on the last page), so a task edited between pages is neither skipped nor shown twice.
    """
    limit = clip_limit(limit, TASKS_PAGE_MAX)
    fingerprint = query_fingerprint("tasks_view", include_done, assignee, q)
    after = read_item_cursor(cursor, fingerprint)
    now = agg.local_day.now()
    filters: dict[str, Any] = {
        "is_task": True,
        "done": None if include_done else False,
        "include_snoozed": True,
    }
    text = (q or "").strip().lstrip("#").strip()
    if len(text) > MAX_QUERY_LEN:
        raise ValidationError(field="q", reason=f"must be <= {MAX_QUERY_LEN} chars")
    # The tab counts follow the search and assignee too, so the numbers describe the list on screen.
    narrowed: dict[str, Any] = {"text_match": text} if text else {}
    wanted = (assignee or "").strip()
    if wanted.lower() == "me":
        narrowed["mine_name"] = await agg.cache.get_my_name()
    elif wanted:
        narrowed["assignee"] = wanted
    filters.update(narrowed)
    fetched = await agg.cache.find_item_rows(
        **filters,
        limit=limit + 1,
        after=after,
        projection="summary",
        order_by="due",
        order="asc",
    )
    rows = fetched[:limit]
    last = rows[-1] if rows else None
    next_cursor = (
        item_cursor(str(last["due_at"] or ""), str(last["id"]), fingerprint)
        if last is not None and len(fetched) > limit
        else None
    )
    total = await agg.cache.count_item_rows(**filters)
    graph = await agg.relationship_graph()
    projects = {str(p["id"]): str(p["name"]) for p in await agg.cache.list_project_rows()}
    tags = await tag_names(agg, [str(r["id"]) for r in rows])
    priorities = await agg.cache.get_priorities([str(r["id"]) for r in rows])
    items = [
        task_row(r, graph=graph, projects=projects, tags=tags, now=now, priorities=priorities)
        for r in rows
    ]
    counts: dict[str, int] = defaultdict(int)
    for it in items:
        counts["all"] += 1
        counts[it["status"]] += 1
        if it["due_at"] is None:
            counts["no_due"] += 1
        due = parse_time(it["due_at"])
        if due is not None and due.astimezone(now.tzinfo).date() == now.date() and not it["done"]:
            counts["due_today"] += 1
    done_total = await agg.cache.count_items(is_task=True, done=True, include_archived=False)
    return {
        "items": items,
        "counts": dict(counts),
        "tab_counts": await _tab_counts(agg, narrowed),
        "done_total": done_total,
        "total": total,
        "limit": limit,
        "next_cursor": next_cursor,
        "now": now.astimezone(UTC).isoformat(),
    }


async def _tab_counts(agg: AggregatorService, narrowed: dict[str, Any]) -> dict[str, int]:
    """Open tasks per Tasks tab, counted in SQL over every row, so they hold past the row cap.

    Same filters as the list (snoozed tasks included) and the same precedence as a row's status:
    an overdue task that also waits on a blocker is counted as overdue, not waiting. ``narrowed``
    is the text search and assignee (if any), so the counts follow them.
    """
    day = agg.local_day
    start = day.start_of(day.today())
    tomorrow = day.start_of(day.today() + timedelta(days=1))
    count = agg.cache.count_item_rows
    base: dict[str, Any] = {"is_task": True, "done": False, "include_snoozed": True, **narrowed}
    blocked = await count(**base, blocked=True)
    return {
        "all": await count(**base),
        "overdue": await count(**base, overdue_before=start),
        "today": await count(**base, due_from=start, due_until=tomorrow),
        "waiting": blocked - await count(**base, blocked=True, overdue_before=start),
        "nodue": await count(**base, no_due=True),
    }


async def tasks_by_project(agg: AggregatorService) -> dict[str, Any]:
    """Open-task figures per project for the Projects page, over every open task (no row cap).

    Per project: open, overdue, waiting and dated counts, the next task due, and the source most
    of its open tasks come from. ``open_tasks`` is the total; tasks without a project are left out.
    """
    now = agg.local_day.now()
    rows = await agg.cache.find_item_rows(
        is_task=True,
        done=False,
        limit=NO_LIMIT,
        projection="summary",
        include_snoozed=True,
        order_by="due",
        order="asc",
    )
    graph = await agg.relationship_graph()
    figures: dict[str, dict[str, Any]] = {}
    sources: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        if not row["project_id"]:
            continue
        pid = str(row["project_id"])
        entry = figures.setdefault(
            pid, {"open": 0, "overdue": 0, "waiting": 0, "dated": 0, "next_due": None}
        )
        status = task_status(row, len(open_blockers(graph, str(row["id"]))), now)
        entry["open"] += 1
        if status in ("overdue", "waiting"):
            entry[status] += 1
        if row["due_at"]:
            entry["dated"] += 1
            if entry["next_due"] is None:  # rows come earliest due first
                entry["next_due"] = {
                    "id": str(row["id"]),
                    "title": row["title"],
                    "due_at": row["due_at"],
                }
        sources[pid][str(row["source"])] += 1
    for pid, entry in figures.items():
        entry["source"] = sources[pid].most_common(1)[0][0]
    return {"open_tasks": len(rows), "projects": figures}


async def task_statuses(agg: AggregatorService, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Status, days overdue and open blockers per task id; notes and unknown ids are left out."""
    if len(ids) > MAX_STATUS_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_STATUS_IDS} ids per request")
    return await statuses_for(agg, ids)


async def statuses_for(agg: AggregatorService, ids: list[str]) -> dict[str, dict[str, Any]]:
    """`task_statuses` without the request-size cap, for ids the server has just listed itself."""
    rows = [r for r in await agg.cache.get_item_rows_by_ids(ids) if r["is_task"]]
    if not rows:
        return {}
    graph = await agg.relationship_graph()
    now = agg.local_day.now()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        item_id = str(row["id"])
        waiting = len(open_blockers(graph, item_id))
        out[item_id] = {
            "status": "placeholder" if row["is_placeholder"] else task_status(row, waiting, now),
            "days_overdue": days_overdue(row, now),
            "waiting_on": waiting,
        }
    return out
