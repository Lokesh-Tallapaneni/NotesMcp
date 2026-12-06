"""Today read model for the Today page."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.relationships import longest_waiting_chain, open_blockers
from notesmcp.services._shared import (
    BACK_FROM_SNOOZE_SHOWN,
    parse_time,
    tag_names,
    task_row,
)

# Today lists at most this many overdue tasks; the response says how many there are in all.
ACT_NOW_OVERDUE_SHOWN = 100

# How project pickers join a project path (NM.projectTree).
PATH_SEPARATOR = " › "  # noqa: RUF001


async def close_the_day(agg: AggregatorService) -> dict[str, Any]:
    """What the day came to: finished today, still open from today, and what is set for tomorrow."""
    day = agg.local_day
    today = day.today()
    start = day.start_of(today)
    tomorrow_start = day.start_of(today + timedelta(days=1))
    after_tomorrow = day.start_of(today + timedelta(days=2))
    finished = await agg.cache.find_item_rows(
        is_task=True,
        done=True,
        done_after=start,
        limit=NO_LIMIT,
        projection="summary",
        order_by="updated",
        order="desc",
    )
    open_rows = await agg.cache.find_item_rows(
        is_task=True, done=False, limit=NO_LIMIT, projection="summary", order_by="due", order="asc"
    )
    # Only plans up to tomorrow matter here: rolled-over ones, today's and tomorrow's.
    plans = await agg.cache.get_plans(up_to=(today + timedelta(days=1)).isoformat())

    def brief(row: dict[str, Any]) -> dict[str, Any]:
        return {"id": str(row["id"]), "title": row["title"], "due_at": row["due_at"]}

    def due_in(row: dict[str, Any], lo: datetime, hi: datetime) -> bool:
        due = parse_time(row["due_at"])
        return due is not None and lo <= due < hi

    def planned_for(row: dict[str, Any], iso: str) -> bool:
        return plans.get(str(row["id"]), {}).get("day") == iso

    today_iso = today.isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()
    beginning = datetime.min.replace(tzinfo=start.tzinfo)
    slipped = [
        {**brief(r), "deadline": due_in(r, beginning, tomorrow_start)}
        for r in open_rows
        if due_in(r, beginning, tomorrow_start)
        or (str(r["id"]) in plans and str(plans[str(r["id"])]["day"]) <= today_iso)
    ]
    coming = [
        brief(r)
        for r in open_rows
        if due_in(r, tomorrow_start, after_tomorrow) or planned_for(r, tomorrow_iso)
    ]
    return {
        "date": today_iso,
        "done": [brief(r) for r in finished],
        "slipped": slipped,
        "tomorrow": coming,
    }


async def today_view(agg: AggregatorService) -> dict[str, Any]:
    """Everything the Today page shows, in one call."""
    day = agg.local_day
    now = day.now()
    today = now.date()
    start = day.start_of(today)
    tomorrow = day.start_of(today + timedelta(days=1))
    week_end = day.start_of(today + timedelta(days=8))
    graph = await agg.relationship_graph()
    project_rows = {str(p["id"]): p for p in await agg.cache.list_project_rows()}
    projects = {pid: str(p["name"]) for pid, p in project_rows.items()}

    # The lists come from the same bounded queries as the today API (``agg.today``).
    buckets = await agg.today()
    overdue_ids = [str(i.id) for i in buckets.overdue]
    hidden = set(overdue_ids[ACT_NOW_OVERDUE_SHOWN:])
    act_ids = [i for i in overdue_ids if i not in hidden] + [str(i.id) for i in buckets.due_today]
    plans = await agg.cache.get_plans(up_to=today.isoformat())
    planned_ids = [str(i.id) for i in buckets.planned_today]
    week_raw = await agg.cache.find_item_rows(
        is_task=True,
        done=False,
        due_after=tomorrow,
        due_before=week_end,
        limit=NO_LIMIT,
        projection="summary",
        order_by="due",
        order="asc",
    )
    listed_ids = list(dict.fromkeys(act_ids + planned_ids + [str(r["id"]) for r in week_raw]))
    rows = {str(r["id"]): r for r in await agg.cache.get_item_rows_by_ids(listed_ids)}
    tags = await tag_names(agg, listed_ids)
    priorities = await agg.cache.get_priorities(listed_ids)

    def shape(row: dict[str, Any]) -> dict[str, Any]:
        return task_row(
            row, graph=graph, projects=projects, tags=tags, now=now, priorities=priorities
        )

    act_now = [shape(rows[i]) for i in act_ids if i in rows]
    planned = [
        {**shape(rows[i]), "plan": plans[i]} for i in planned_ids if i in rows and i in plans
    ]
    # A plan that slipped to a later day rolls over as an ordinary planned task, never as late.
    planned_evening = [
        r for r in planned if r["plan"]["evening"] and r["plan"]["day"] == today.isoformat()
    ]
    planned_today = [r for r in planned if r not in planned_evening]
    rest_of_week = [shape(r) for r in week_raw]

    chain = longest_waiting_chain(graph)
    holding_up = [{"id": n.id, "title": n.title, "done": n.done} for n in chain]

    monday = today - timedelta(days=today.weekday())
    week_start = day.start_of(monday)
    stats = await agg.stats(days=14)
    last_week_start = day.start_of(monday - timedelta(days=7))

    async def completed_between(lo: datetime, hi: datetime) -> int:
        since_lo = await agg.cache.count_item_rows(
            is_task=True, done_after=lo, include_archived=True
        )
        since_hi = await agg.cache.count_item_rows(
            is_task=True, done_after=hi, include_archived=True
        )
        return since_lo - since_hi

    # Totals count every open task; overdue uses the same set as the lists above.
    overdue_set = set(overdue_ids)
    open_rows = await agg.cache.find_item_rows(
        is_task=True, done=False, limit=NO_LIMIT, projection="summary"
    )
    by_project: dict[str | None, dict[str, int]] = defaultdict(
        lambda: {"open": 0, "overdue": 0, "waiting": 0, "done": 0}
    )
    for r in open_rows:
        item_id = str(r["id"])
        tally = by_project[str(r["project_id"]) if r["project_id"] in project_rows else None]
        tally["open"] += 1
        if item_id in overdue_set:
            tally["overdue"] += 1
        elif open_blockers(graph, item_id):
            tally["waiting"] += 1
    for pid, done in (await agg.cache.tally_by("project_id")).items():
        by_project[pid if pid in project_rows else None]["done"] += done.done

    recent = await agg.recent_activity(limit=6)
    listed = {str(r["id"]) for r in act_now}
    woken = await agg.cache.find_item_rows(
        snoozed_between=(start, tomorrow),
        include_snoozed=True,
        limit=NO_LIMIT,
        projection="summary",
    )
    # A task already under "act now" is not listed a second time as a snooze return.
    snoozed_back = [r for r in woken if str(r["id"]) not in listed][:BACK_FROM_SNOOZE_SHOWN]
    return {
        "date": today.isoformat(),
        "act_now": act_now,
        "overdue_total": len(overdue_ids),
        "overdue_hidden": len(hidden),
        "planned": planned_today,
        "planned_evening": planned_evening,
        "holding_up": holding_up,
        "rest_of_week": rest_of_week,
        "week": {
            "done": await completed_between(week_start, now + timedelta(days=1)),
            "done_last_week": await completed_between(last_week_start, week_start),
            "done_unreviewed": await agg.cache.count_unreviewed_completions(week_start),
            "overdue": len(overdue_ids),
            "open": len(open_rows),
        },
        "by_project": sorted(
            (
                {"project": _project_path(pid, project_rows) if pid else "No project", **tally}
                for pid, tally in by_project.items()
            ),
            key=lambda row: str(row["project"]),
        ),
        "created_per_day": stats["created_per_day"],
        "done_per_day": stats["done_per_day"],
        "recent": [
            {
                "kind": e.kind,
                "item_id": str(e.item_id),
                "item_title": e.title,
                "at": e.occurred_at.isoformat(),
            }
            for e in recent
        ],
        "back_from_snooze": [
            {
                "id": str(r["id"]),
                "title": r["title"],
                "source": r["source"],
                "done": bool(r["done"]),
            }
            for r in snoozed_back
        ],
        "pinned_notes": await _pinned_notes(agg),
    }


def _project_path(pid: str, projects: dict[str, dict[str, Any]]) -> str:
    """The project's name after its ancestors' names, as pickers show it."""
    names: list[str] = []
    seen: set[str] = set()
    at: str | None = pid
    while at and at in projects and at not in seen:
        seen.add(at)
        names.append(str(projects[at]["name"]))
        at = str(projects[at]["parent_id"]) if projects[at]["parent_id"] else None
    return PATH_SEPARATOR.join(reversed(names))


async def _pinned_notes(agg: AggregatorService) -> list[dict[str, Any]]:
    ids = await agg.cache.list_pinned_ids()
    rows = {str(r["id"]): r for r in await agg.cache.get_item_rows_by_ids(ids)}
    return [
        {"id": i, "title": rows[i]["title"], "updated_at": rows[i]["updated_at"]}
        for i in ids
        if i in rows and not rows[i]["archived"]
    ]
