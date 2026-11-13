"""Row-shaping helpers shared by the task, today, project and item read models."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.clock import start_of_day
from notesmcp.core.errors import NotFoundError
from notesmcp.core.relationships import Graph, open_blockers

TASK_ROW_CAP = 2000
BACK_FROM_SNOOZE_SHOWN = 10  # the Today view lists at most this many snooze returns


async def require_item(agg: AggregatorService, item_id: str) -> dict[str, Any]:
    """The cached item row, or ``NotFoundError``."""
    row = await agg.cache.get_item_row(item_id)
    if row is None:
        raise NotFoundError(f"item not found: {item_id}")
    return row


async def require_project(agg: AggregatorService, project_id: str) -> dict[str, Any]:
    """The cached project row, or ``NotFoundError``."""
    row = await agg.cache.get_project_row(project_id)
    if row is None:
        raise NotFoundError(f"project not found: {project_id}")
    return row


def parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def task_status(row: dict[str, Any], waiting: int, now: datetime) -> str:
    if row["done"]:
        return "done"
    due = parse_time(row["due_at"])
    if due is not None and due < start_of_day(now):
        return "overdue"
    if waiting:
        return "waiting"
    return "open"


def days_overdue(row: dict[str, Any], now: datetime) -> int:
    due = parse_time(row["due_at"])
    if due is None:
        return 0
    start = start_of_day(now)
    return max(0, (start - start_of_day(due)).days)


async def tag_names(agg: AggregatorService, ids: list[str]) -> dict[str, list[str]]:
    tags = {str(t["id"]): str(t["name"]) for t in await agg.cache.list_tag_rows()}
    by_item = await agg.cache.get_tag_ids_for_items(ids)
    return {i: sorted(tags[t] for t in by_item.get(i, ()) if t in tags) for i in ids}


def task_row(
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
    holds_up = len(graph.blocked_by(item_id))
    return {
        "id": item_id,
        "title": row["title"],
        "status": task_status(row, waiting, now),
        "days_overdue": days_overdue(row, now),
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
