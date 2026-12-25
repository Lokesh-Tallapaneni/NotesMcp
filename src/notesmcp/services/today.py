"""Today read model for the Today page."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService, row_ref
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.models import Item
from notesmcp.core.relationships import longest_waiting_chain
from notesmcp.core.views import BUCKET_ORDER, REVIEW_BUCKETS, TODAY_BUCKETS
from notesmcp.services._shared import (
    BACK_FROM_SNOOZE_SHOWN,
    TaskRow,
    parse_time,
    project_path,
    tag_names,
    task_row,
)
from notesmcp.services.item_queries import rows_after, sort_value
from notesmcp.services.pagination import (
    CappedBuckets,
    cap_buckets,
    query_fingerprint,
    read_bucket_cursor,
)

# Today lists at most this many overdue tasks; the response says how many there are in all.
ACT_NOW_OVERDUE_SHOWN = 100

# How project pickers join a project path (NM.projectTree).


class DayEntry(TypedDict):
    id: str
    title: str
    due_at: str | None


class DayClose(TypedDict):
    date: str
    done: list[DayEntry]
    slipped: list[dict[str, Any]]
    # How many slipped in all: the list holds at most ACT_NOW_OVERDUE_SHOWN overdue tasks.
    slipped_total: int
    tomorrow: list[DayEntry]


class TodayWeek(TypedDict):
    done: int
    done_last_week: int
    done_unreviewed: int
    overdue: int
    open: int


class PlanView(TypedDict):
    day: str
    evening: bool


class PlannedRow(TaskRow):
    plan: PlanView


class HoldingUp(TypedDict):
    id: str
    title: str
    done: bool
    ref: str | None


class ProjectTally(TypedDict):
    project: str
    project_id: str | None
    open: int
    overdue: int
    waiting: int
    done: int


class RecentEntry(TypedDict):
    kind: str
    item_id: str
    item_title: str
    at: str


class SnoozeReturn(TypedDict):
    id: str
    title: str
    source: str
    done: bool


class PinnedNote(TypedDict):
    id: str
    title: str
    updated_at: str


class TodayView(TypedDict):
    date: str
    act_now: list[TaskRow]
    overdue_total: int
    overdue_hidden: int
    planned: list[PlannedRow]
    planned_evening: list[PlannedRow]
    holding_up: list[HoldingUp]
    rest_of_week: list[TaskRow]
    week: TodayWeek
    by_project: list[ProjectTally]
    created_per_day: dict[str, int]
    done_per_day: dict[str, int]
    recent: list[RecentEntry]
    back_from_snooze: list[SnoozeReturn]
    pinned_notes: list[PinnedNote]


def _position(bucket: str, item: Item) -> tuple[str, str]:
    """Where ``item`` sits in ``bucket``'s order: what its cursor resumes after."""
    return sort_value(item, BUCKET_ORDER[bucket][0]), str(item.id)


def _ref(row: dict[str, Any] | None) -> str | None:
    """The id people quote for a chain task (#123), when its row is stored."""
    return row_ref(row) if row else None


async def today_buckets(
    agg: AggregatorService, *, cap: int, bucket: str | None = None, cursor: str | None = None
) -> CappedBuckets[Item]:
    """Today's triage for agents: the buckets the Today page starts from, at most ``cap`` each.

    With ``bucket`` only that bucket is answered, after the row ``cursor`` left it at, so rows
    added or edited between pages are neither repeated nor make others skipped.
    """
    query = query_fingerprint("today", agg.local_day.today())
    after = read_bucket_cursor(cursor, bucket, TODAY_BUCKETS, query)
    names = TODAY_BUCKETS if bucket is None else (bucket,)

    async def read(name: str) -> tuple[Sequence[Item], int]:
        if name == "planned_today":
            planned = await agg.planned_today()
            return rows_after(planned, after, *BUCKET_ORDER[name])[: cap + 1], len(planned)
        # One row past the cap says whether the bucket goes on.
        return await agg.today_bucket(name, after=after, limit=cap + 1)

    # The buckets do not depend on each other: each reads on its own connection, side by side.
    read_all = await asyncio.gather(*(read(name) for name in names))
    pages = {name: page for name, (page, _) in zip(names, read_all, strict=True)}
    totals = {name: total for name, (_, total) in zip(names, read_all, strict=True)}
    return cap_buckets(pages, cap, query=query, totals=totals, position=_position)


async def review_buckets(
    agg: AggregatorService,
    *,
    since: datetime,
    cap: int,
    bucket: str | None = None,
    cursor: str | None = None,
) -> CappedBuckets[Item]:
    """The weekly review since ``since``: created, completed, still open and stale.

    With ``bucket`` only that bucket is answered, after the row ``cursor`` left it at.
    """
    query = query_fingerprint("review", since.isoformat())
    after = read_bucket_cursor(cursor, bucket, REVIEW_BUCKETS, query)
    names = REVIEW_BUCKETS if bucket is None else (bucket,)
    # One row past the cap says whether the bucket goes on; the buckets are read side by side.
    read_all = await asyncio.gather(
        *(agg.review_bucket(since, name, after=after, limit=cap + 1) for name in names)
    )
    pages: dict[str, Sequence[Item]] = {
        name: page for name, (page, _) in zip(names, read_all, strict=True)
    }
    totals = {name: total for name, (_, total) in zip(names, read_all, strict=True)}
    return cap_buckets(pages, cap, query=query, totals=totals, position=_position)


async def close_the_day(agg: AggregatorService) -> DayClose:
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
    # Only plans up to tomorrow matter here: rolled-over ones, today's and tomorrow's.
    plans = await agg.cache.get_plans(up_to=(today + timedelta(days=1)).isoformat())
    # Read only what can be listed: the latest overdue tasks, as many as Today shows (every one
    # ever would have no bound), what is due tomorrow, and planned ones.
    overdue = await agg.cache.find_item_rows(
        is_task=True,
        done=False,
        due_before=tomorrow_start,
        limit=ACT_NOW_OVERDUE_SHOWN,
        projection="summary",
        order_by="due",
        order="desc",
    )
    overdue_total = await agg.cache.count_item_rows(
        is_task=True, done=False, due_before=tomorrow_start
    )
    due_tomorrow = await agg.cache.find_item_rows(
        is_task=True,
        done=False,
        due_after=tomorrow_start,
        due_before=after_tomorrow,
        limit=NO_LIMIT,
        projection="summary",
    )
    due_soon = [*overdue, *due_tomorrow]
    seen = {str(r["id"]) for r in due_soon}
    beginning = datetime.min.replace(tzinfo=start.tzinfo)

    def due_in(row: dict[str, Any], lo: datetime, hi: datetime) -> bool:
        due = parse_time(row["due_at"])
        return due is not None and lo <= due < hi

    planned_rows = [
        r
        for r in await agg.cache.get_item_rows_by_ids(sorted(set(plans) - seen))
        if r["is_task"]
        and not (r["done"] or r["archived"] or r["is_placeholder"])
        and not _snoozed(r, day.now())
    ]
    # A planned task that is overdue belongs to the overdue set: one not in the slice read above
    # is past the cap, counted in overdue_total and never listed as slipped; it still shows as
    # set for tomorrow when that is its plan.
    past_cap = {str(r["id"]) for r in planned_rows if due_in(r, beginning, tomorrow_start)}
    open_rows = sorted([*due_soon, *planned_rows], key=_due_order)

    def brief(row: dict[str, Any]) -> DayEntry:
        return {"id": str(row["id"]), "title": row["title"], "due_at": row["due_at"]}

    def planned_for(row: dict[str, Any], iso: str) -> bool:
        return plans.get(str(row["id"]), {}).get("day") == iso

    today_iso = today.isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()
    slipped = [
        # The plan it had, so moving it to tomorrow can be undone exactly.
        {
            **brief(r),
            "deadline": due_in(r, beginning, tomorrow_start),
            "plan": plans.get(str(r["id"])),
        }
        for r in open_rows
        if str(r["id"]) not in past_cap
        and (
            due_in(r, beginning, tomorrow_start)
            or (str(r["id"]) in plans and str(plans[str(r["id"])]["day"]) <= today_iso)
        )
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
        # Every overdue task once (those past the slice are counted, never listed), and the
        # planned ones that are not overdue.
        "slipped_total": overdue_total + sum(1 for s in slipped if not s["deadline"]),
        "tomorrow": coming,
    }


def _due_order(row: dict[str, Any]) -> tuple[float, str]:
    """The cache's ``order_by="due"`` ascending: no due date first, then by instant, then id."""
    due = parse_time(row["due_at"])
    return (due.timestamp() if due is not None else float("-inf"), str(row["id"]))


def _snoozed(row: dict[str, Any], now: datetime) -> bool:
    until = parse_time(row["snoozed_until"])
    return until is not None and until > now


async def today_view(agg: AggregatorService) -> TodayView:
    """Everything the Today page shows, in one call."""
    day = agg.local_day
    now = day.now()
    today = now.date()
    start = day.start_of(today)
    tomorrow = day.start_of(today + timedelta(days=1))
    week_end = day.start_of(today + timedelta(days=8))
    graph = await agg.relationship_graph()
    project_rows = {str(p["id"]): p for p in await agg.cache.list_project_rows()}

    # The lists come from the same bounded queries as the today API (``agg.today``).
    overdue, due_today, planned_items = await agg.today_to_act_on(
        overdue_limit=ACT_NOW_OVERDUE_SHOWN
    )
    overdue_ids = [str(i.id) for i in overdue]
    act_ids = overdue_ids + [str(i.id) for i in due_today]
    plans = await agg.cache.get_plans(up_to=today.isoformat())
    planned_ids = [str(i.id) for i in planned_items]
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
    chain = longest_waiting_chain(graph)
    listed_ids = list(dict.fromkeys(act_ids + planned_ids + [str(r["id"]) for r in week_raw]))
    chain_ids = [n.id for n in chain if n.id not in listed_ids]
    rows = {str(r["id"]): r for r in await agg.cache.get_item_rows_by_ids(listed_ids + chain_ids)}
    tags = await tag_names(agg, listed_ids)
    priorities = await agg.cache.get_priorities(listed_ids)

    def shape(row: dict[str, Any]) -> TaskRow:
        return task_row(
            row, graph=graph, projects=project_rows, tags=tags, now=now, priorities=priorities
        )

    act_now = [shape(rows[i]) for i in act_ids if i in rows]
    planned: list[PlannedRow] = [
        {**shape(rows[i]), "plan": _plan(plans[i])} for i in planned_ids if i in rows and i in plans
    ]
    # A plan that slipped to a later day rolls over as an ordinary planned task, never as late.
    planned_evening = [
        r for r in planned if r["plan"]["evening"] and r["plan"]["day"] == today.isoformat()
    ]
    planned_today = [r for r in planned if r not in planned_evening]
    rest_of_week = [shape(r) for r in week_raw]

    holding_up: list[HoldingUp] = [
        {"id": n.id, "title": n.title, "done": n.done, "ref": _ref(rows.get(n.id))} for n in chain
    ]

    monday = today - timedelta(days=today.weekday())
    week_start = day.start_of(monday)
    stats = await agg.stats(days=14)
    last_week_start = day.start_of(monday - timedelta(days=7))

    # Tasks done since each boundary; a week's count is the difference of two.
    done_since_last_week, done_since_week, done_since_tomorrow = await asyncio.gather(
        *(
            agg.cache.count_item_rows(is_task=True, done_after=at, include_archived=True)
            for at in (last_week_start, week_start, now + timedelta(days=1))
        )
    )

    # Totals count every open task in SQL; overdue wins over waiting, as in a row's status.
    by_project: dict[str | None, dict[str, int]] = defaultdict(
        lambda: {"open": 0, "overdue": 0, "waiting": 0, "done": 0}
    )
    per_project = agg.cache.count_item_rows_by_project
    open_tasks: dict[str, Any] = {"is_task": True, "done": False}
    late = {**open_tasks, "overdue_before": start}
    blocked_late = await per_project(**late, blocked=True)
    for name, counts in (
        ("open", await per_project(**open_tasks)),
        ("overdue", await per_project(**late)),
        ("waiting", await per_project(**open_tasks, blocked=True)),
    ):
        for pid, n in counts.items():
            known = pid if pid in project_rows else None
            by_project[known][name] += n - (blocked_late.get(pid, 0) if name == "waiting" else 0)
    open_total = sum(t["open"] for t in by_project.values())
    overdue_total = sum(t["overdue"] for t in by_project.values())
    for pid, done in (await agg.cache.count_by("project_id")).items():
        by_project[pid if pid in project_rows else None]["done"] += done.done

    recent = await agg.recent_activity(limit=6)
    listed = {str(r["id"]) for r in act_now}
    # Woke today and already awake: a snooze that ends later today is still asleep (D14).
    woken = await agg.cache.find_item_rows(
        snoozed_between=(start, now),
        include_snoozed=True,
        limit=BACK_FROM_SNOOZE_SHOWN + len(listed),
        projection="summary",
    )
    # A task already under "act now" is not listed a second time as a snooze return.
    snoozed_back = [r for r in woken if str(r["id"]) not in listed][:BACK_FROM_SNOOZE_SHOWN]
    return {
        "date": today.isoformat(),
        "act_now": act_now,
        "overdue_total": overdue_total,
        "overdue_hidden": overdue_total - len(overdue_ids),
        "planned": planned_today,
        "planned_evening": planned_evening,
        "holding_up": holding_up,
        "rest_of_week": rest_of_week,
        "week": {
            "done": done_since_week - done_since_tomorrow,
            "done_last_week": done_since_last_week - done_since_week,
            "done_unreviewed": await agg.cache.count_unreviewed_completions(week_start),
            "overdue": overdue_total,
            "open": open_total,
        },
        "by_project": sorted(
            (
                ProjectTally(
                    project=project_path(pid, project_rows) if pid else "No project",
                    project_id=pid,
                    open=tally["open"],
                    overdue=tally["overdue"],
                    waiting=tally["waiting"],
                    done=tally["done"],
                )
                for pid, tally in by_project.items()
            ),
            key=lambda row: row["project"],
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


def _plan(stored: dict[str, object]) -> PlanView:
    return {"day": str(stored["day"]), "evening": bool(stored["evening"])}


async def _pinned_notes(agg: AggregatorService) -> list[PinnedNote]:
    ids = await agg.cache.list_pinned_ids()
    rows = {str(r["id"]): r for r in await agg.cache.get_item_rows_by_ids(ids)}
    return [
        {"id": i, "title": rows[i]["title"], "updated_at": rows[i]["updated_at"]}
        for i in ids
        if i in rows and not rows[i]["archived"]
    ]
