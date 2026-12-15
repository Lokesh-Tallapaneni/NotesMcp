"""Tasks read model for the Tasks page."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, date, timedelta
from typing import Any, Literal, TypedDict, get_args

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import Order, OrderBy
from notesmcp.core.relationships import open_blockers
from notesmcp.services._shared import (
    TASK_ROW_CAP,
    TaskRow,
    days_overdue,
    parse_time,
    tag_names,
    task_row,
    task_status,
)
from notesmcp.services.guards import require_source
from notesmcp.services.pagination import (
    PageFields,
    clip_limit,
    item_cursor,
    query_fingerprint,
    read_item_cursor,
)
from notesmcp.services.project_updates import project_health

MAX_STATUS_IDS = 100
MAX_QUERY_LEN = 200
# The most rows one tasks/view page returns (and its default page size).
TASKS_PAGE_MAX = TASK_ROW_CAP

# A Tasks tab, "upcoming" (due today or later, for the phone's Upcoming), "inbox" (the Inbox:
# no project and no date, newest capture first, as the web Inbox) or "open" (neither overdue nor
# waiting, the Open column of Insights); "all" is every task.
TasksTab = Literal["all", "overdue", "today", "waiting", "nodue", "upcoming", "inbox", "open"]
# A due week as Insights keys it: an ISO week (2026-W51), or "none" for tasks without a date.
_ISO_WEEK = re.compile(r"^(\d{4})-W(\d{2})$")
_COUNTED_TABS: tuple[TasksTab, ...] = ("all", "overdue", "today", "waiting", "nodue")


class TasksView(PageFields):
    items: list[TaskRow]
    total: int
    counts: dict[str, int]
    tab_counts: dict[str, int]
    done_total: int
    now: str


class TasksByProject(TypedDict):
    open_tasks: int
    projects: dict[str, dict[str, Any]]
    health: dict[str, str]


async def tasks_view(
    agg: AggregatorService,
    *,
    include_done: bool = False,
    limit: int = TASKS_PAGE_MAX,
    cursor: str | None = None,
    assignee: str | None = None,
    q: str | None = None,
    tab: TasksTab = "all",
    source: str | None = None,
    project_id: str | None = None,
    tag: str | None = None,
    due_week: str | None = None,
    include_snoozed: bool = True,
) -> TasksView:
    """One page of tasks (due first, then id) with the facts the Tasks page groups by.

    ``tab`` keeps the tasks of one Tasks tab, chosen in SQL with the filters its count uses, so
    the list and the number on its tab describe the same set. ``total`` counts every matching
    task; ``next_cursor`` continues after the last row shown (null on the last page), so a task
    edited between pages is neither skipped nor shown twice. ``project_id``, ``tag`` and
    ``due_week`` narrow the list to one Insights cell; ``include_snoozed=False`` leaves snoozed
    tasks out, as Insights counts them.
    """
    if tab not in get_args(TasksTab):
        raise ValidationError(field="tab", reason=f"must be one of {', '.join(get_args(TasksTab))}")
    require_source(agg, source)
    limit = clip_limit(limit, TASKS_PAGE_MAX)
    fingerprint = query_fingerprint(
        "tasks_view",
        include_done,
        assignee,
        q,
        tab,
        source,
        project_id,
        tag,
        due_week,
        include_snoozed,
    )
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
    # Tab counts follow the search, assignee and source, so they describe the list on screen.
    narrowed: dict[str, Any] = {"text_match": text} if text else {}
    if source:
        narrowed["source"] = source
    wanted = (assignee or "").strip()
    if wanted.lower() == "me":
        narrowed["mine_name"] = await agg.cache.get_my_name()
    elif wanted:
        narrowed["assignee"] = wanted
    narrowed.update(_cell_filters(agg, project_id, tag, due_week, include_snoozed))
    filters.update(_both(narrowed, _tab_filters(agg, tab)))
    # The Inbox lists the newest capture first, as on the web; every other tab is due first.
    newest_first = tab == "inbox"
    order_by: OrderBy = "created" if newest_first else "due"
    order: Order = "desc" if newest_first else "asc"
    sort_key = "created_at" if newest_first else "due_at"
    fetched = await agg.cache.find_item_rows(
        **filters,
        limit=limit + 1,
        after=after,
        projection="summary",
        order_by=order_by,
        order=order,
    )
    rows = fetched[:limit]
    last = rows[-1] if rows else None
    next_cursor = (
        item_cursor(str(last[sort_key] or ""), str(last["id"]), fingerprint)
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
    # What "Show done" adds: the list's own filters (search, assignee, source), done only.
    done_total = await agg.cache.count_item_rows(
        **{"is_task": True, "done": True, "include_snoozed": True, **narrowed}
    )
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


def _tab_filters(agg: AggregatorService, tab: TasksTab) -> dict[str, Any]:
    """The filters that pick one tab's tasks, in the server's day.

    Same precedence as a row's status: an overdue task that also waits on a blocker is overdue,
    not waiting.
    """
    day = agg.local_day
    start = day.start_of(day.today())
    tomorrow = day.start_of(day.today() + timedelta(days=1))
    by_tab: dict[TasksTab, dict[str, Any]] = {
        "all": {},
        "overdue": {"overdue_before": start},
        "today": {"due_from": start, "due_until": tomorrow},
        "waiting": {"blocked": True, "not_overdue_before": start},
        "nodue": {"no_due": True},
        "upcoming": {"due_from": start},
        "inbox": _inbox_filters(agg),
        "open": {"not_overdue_before": start, "ready_only": True},
    }
    return by_tab[tab]


def _both(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Filters that must all hold: two due ranges (a due week and the Due today tab) intersect."""
    out = {**first, **second}
    for key, pick in (("due_from", max), ("due_until", min)):
        if key in first and key in second:
            out[key] = pick(first[key], second[key])
    return out


def _cell_filters(
    agg: AggregatorService,
    project_id: str | None,
    tag: str | None,
    due_week: str | None,
    include_snoozed: bool,
) -> dict[str, Any]:
    """The filters for one Insights cell: its project, tag or due week, snoozed tasks as counted."""
    out: dict[str, Any] = {} if include_snoozed else {"include_snoozed": False}
    if project_id:
        out["project_id"] = project_id
    if tag and tag.strip():
        # A cell names a stored tag exactly; "#ops" and "ops" can be two tags.
        out["tags"] = (tag.strip(),)
    if due_week == "none":
        out["no_due"] = True
    elif due_week:
        out.update(_week_range(agg, due_week))
    return out


def _week_range(agg: AggregatorService, due_week: str) -> dict[str, Any]:
    """``due_from`` and ``due_until`` of an ISO week (``2026-W51``) in the server's zone."""
    match = _ISO_WEEK.match(due_week)
    try:
        if match is None:
            raise ValueError(due_week)
        monday = date.fromisocalendar(int(match[1]), int(match[2]), 1)
        day = agg.local_day
        return {
            "due_from": day.start_of(monday),
            "due_until": day.start_of(monday + timedelta(days=7)),
        }
    except (ValueError, OverflowError) as e:
        # The last weeks of year 9999 end past the last date Python can hold.
        raise ValidationError(
            field="due_week", reason="must be a week like 2026-W51, or none"
        ) from e


def _inbox_filters(agg: AggregatorService) -> dict[str, Any]:
    """The Inbox's own query (no project, no date, snoozed tasks hidden), so every Inbox agrees."""
    query = agg.inbox_query().row_filters()
    return {key: query[key] for key in ("no_project", "has_due", "include_snoozed")}


async def _tab_counts(agg: AggregatorService, narrowed: dict[str, Any]) -> dict[str, int]:
    """Open tasks per Tasks tab, counted in SQL over every row, so they hold past the row cap.

    Same filters as the list (snoozed tasks included); ``narrowed`` is the text search and
    assignee (if any), so the counts follow them.
    """
    base: dict[str, Any] = {"is_task": True, "done": False, "include_snoozed": True, **narrowed}
    return {
        tab: await agg.cache.count_item_rows(**_both(base, _tab_filters(agg, tab)))
        for tab in _COUNTED_TABS
    }


async def tasks_by_project(agg: AggregatorService) -> TasksByProject:
    """Open-task figures per project for the Projects page, over every open task (no row cap).

    Per project: open, overdue, waiting and dated counts, the next task due, and the source most
    of its open tasks come from. ``open_tasks`` is the total; tasks without a project are left out.
    """
    day = agg.local_day
    start_of_today = day.start_of(day.today())
    now = day.now()
    figures: dict[str, dict[str, Any]] = {}
    for row in await agg.cache.list_open_task_figures(overdue_before=start_of_today):
        next_due = None
        if row["next_id"] is not None:
            next_due = {
                "id": row["next_id"],
                "title": row["next_title"],
                "due_at": row["next_due"],
                "days_overdue": days_overdue({"due_at": row["next_due"]}, now),
            }
        figures[str(row["project_id"])] = {
            "open": int(row["open"]),
            "overdue": int(row["overdue"]),
            "waiting": 0,
            "dated": int(row["dated"]),
            "next_due": next_due,
            "source": str(row["source"]),
        }
    # Waiting needs the dependency graph: only tasks with an open blocker are read.
    graph = await agg.relationship_graph()
    blocked = sorted({b for _, b in graph.blocks if open_blockers(graph, b)})
    for row in await agg.cache.get_item_rows_by_ids(blocked):
        entry = figures.get(str(row["project_id"]))
        hidden = row["done"] or row["archived"] or row["is_placeholder"]
        if (
            entry is not None
            and row["is_task"]
            and not hidden
            and task_status(row, 1, now) == "waiting"
        ):
            entry["waiting"] += 1
    open_tasks = await agg.cache.count_item_rows(is_task=True, done=False, include_snoozed=True)
    return {"open_tasks": open_tasks, "projects": figures, "health": await _health(agg, figures)}


async def _health(agg: AggregatorService, figures: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Each project's health by the project page's rule; a project left out is on track."""
    reported = await agg.cache.get_reported_health()
    health = {
        pid: project_health(None, overdue=f["overdue"], waiting=f["waiting"])
        for pid, f in figures.items()
    }
    health.update(reported)
    return {pid: h for pid, h in health.items() if h != "on_track"}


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
