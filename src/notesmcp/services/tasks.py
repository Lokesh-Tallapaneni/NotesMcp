"""Tasks read model for the Tasks page."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC
from typing import Any

from notesmcp.aggregator import AggregatorService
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

MAX_STATUS_IDS = 100


async def tasks_view(agg: AggregatorService, *, include_done: bool = False) -> dict[str, Any]:
    """Every task with the status, project and dependency facts the Tasks page groups by."""
    now = agg.local_day.now()
    rows = await agg.cache.find_item_rows(
        is_task=True,
        done=None if include_done else False,
        limit=TASK_ROW_CAP,
        projection="summary",
        include_snoozed=True,
        order_by="due",
        order="asc",
    )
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
        "tasks": items,
        "counts": dict(counts),
        "done_total": done_total,
        "truncated": len(rows) >= TASK_ROW_CAP,
        "now": now.astimezone(UTC).isoformat(),
    }


async def task_statuses(agg: AggregatorService, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Status, days overdue and open blockers per task id; notes and unknown ids are left out."""
    if len(ids) > MAX_STATUS_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_STATUS_IDS} ids per request")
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
