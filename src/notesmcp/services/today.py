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
    task_status,
)

# Today lists at most this many overdue tasks; the response says how many there are in all.
ACT_NOW_OVERDUE_SHOWN = 100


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
    plans = await agg.cache.get_plans()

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
    projects = {str(p["id"]): str(p["name"]) for p in await agg.cache.list_project_rows()}

    open_rows = await agg.cache.find_item_rows(
        is_task=True, done=False, limit=NO_LIMIT, projection="summary", order_by="due", order="asc"
    )
    # Every open task counts towards the totals; only the listed ones are shaped into rows.
    status = {
        str(r["id"]): task_status(r, len(open_blockers(graph, str(r["id"]))), now)
        for r in open_rows
    }

    def due_between(row: dict[str, Any], lo: datetime, hi: datetime) -> bool:
        due = parse_time(row["due_at"])
        return due is not None and lo <= due < hi

    act_all = [
        r for r in open_rows if status[str(r["id"])] == "overdue" or due_between(r, start, tomorrow)
    ]
    # The oldest overdue tasks are listed up to a cap; the rest are counted and live on Tasks.
    overdue_ids = [str(r["id"]) for r in act_all if status[str(r["id"])] == "overdue"]
    hidden = set(overdue_ids[ACT_NOW_OVERDUE_SHOWN:])
    act_raw = [r for r in act_all if str(r["id"]) not in hidden]
    plans = await agg.cache.get_plans(up_to=today.isoformat())
    in_act = {str(r["id"]) for r in act_all}
    planned_raw = [r for r in open_rows if str(r["id"]) in plans and str(r["id"]) not in in_act]
    week_raw = [r for r in open_rows if due_between(r, tomorrow, week_end)]
    listed_ids = list(dict.fromkeys(str(r["id"]) for r in act_raw + planned_raw + week_raw))
    tags = await tag_names(agg, listed_ids)
    priorities = await agg.cache.get_priorities(listed_ids)

    def shape(row: dict[str, Any]) -> dict[str, Any]:
        return task_row(
            row, graph=graph, projects=projects, tags=tags, now=now, priorities=priorities
        )

    act_now = [shape(r) for r in act_raw]
    planned = [{**shape(r), "plan": plans[str(r["id"])]} for r in planned_raw]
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

    by_project: dict[str, dict[str, int]] = defaultdict(
        lambda: {"open": 0, "overdue": 0, "waiting": 0, "done": 0}
    )
    for r in open_rows:
        key = (projects.get(str(r["project_id"])) if r["project_id"] else None) or "No project"
        by_project[key]["open"] += 1
        if status[str(r["id"])] in ("overdue", "waiting"):
            by_project[key][status[str(r["id"])]] += 1
    for pid, tally in (await agg.cache.tally_by("project_id")).items():
        name = projects.get(pid, "No project")
        by_project[name]["done"] += tally.done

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
            "overdue": sum(1 for s in status.values() if s == "overdue"),
            "open": len(open_rows),
        },
        "by_project": [{"project": k, **v} for k, v in sorted(by_project.items())],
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


async def _pinned_notes(agg: AggregatorService) -> list[dict[str, Any]]:
    ids = await agg.cache.list_pinned_ids()
    rows = {str(r["id"]): r for r in await agg.cache.get_item_rows_by_ids(ids)}
    return [
        {"id": i, "title": rows[i]["title"], "updated_at": rows[i]["updated_at"]}
        for i in ids
        if i in rows and not rows[i]["archived"]
    ]
