"""Row-shaping helpers shared by the task, today, project and item read models."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any, Literal, TypedDict

from notesmcp.aggregator import AggregatorService

# row_assignee and row_ref are shared with the other services from here (the one private import).
from notesmcp.aggregator._row import iso_to_dt
from notesmcp.aggregator._row import row_assignee as row_assignee
from notesmcp.aggregator._row import row_ref as row_ref
from notesmcp.core.errors import NotFoundError
from notesmcp.core.relationships import Graph, open_blockers
from notesmcp.security import scope

TASK_ROW_CAP = 2000
PATH_SEPARATOR = " › "  # noqa: RUF001
BACK_FROM_SNOOZE_SHOWN = 10  # the Today view lists at most this many snooze returns


async def require_item(
    agg: AggregatorService, item_id: str, access: Literal["read", "write"] = "read"
) -> dict[str, Any]:
    """The cached item row, or ``NotFoundError``; ``write`` also needs a key allowed to write
    in the item's project (a read-only project of a fenced key reads as forbidden)."""
    missing = f"item not found: {item_id}"
    row = await agg.cache.get_item_row(item_id)
    if row is None:
        raise NotFoundError(missing)
    scope.require_project(row.get("project_id"), access, missing=missing)
    return row


async def require_project(
    agg: AggregatorService, project_id: str, access: Literal["read", "write"] = "read"
) -> dict[str, Any]:
    """The cached project row, or ``NotFoundError``; ``write`` also needs a key allowed to write."""
    missing = f"project not found: {project_id}"
    row = await agg.cache.get_project_row(project_id)
    if row is None:
        raise NotFoundError(missing)
    scope.require_project(project_id, access, missing=missing)
    return row


parse_time = iso_to_dt


def _local_due_date(row: dict[str, Any], now: datetime) -> date | None:
    """The due date as a calendar day in ``now``'s zone (the configured server zone)."""
    due = parse_time(row["due_at"])
    return None if due is None else due.astimezone(now.tzinfo).date()


def task_status(row: dict[str, Any], waiting: int, now: datetime) -> str:
    """``now`` is ``LocalDay.now()``: a task is overdue once its due day is before today there."""
    if row["done"]:
        return "done"
    due_day = _local_due_date(row, now)
    if due_day is not None and due_day < now.date():
        return "overdue"
    if waiting:
        return "waiting"
    return "open"


def days_overdue(row: dict[str, Any], now: datetime) -> int:
    """Whole local days between the due day and today (``now`` is ``LocalDay.now()``)."""
    due_day = _local_due_date(row, now)
    if due_day is None:
        return 0
    return max(0, (now.date() - due_day).days)


async def tag_names(agg: AggregatorService, ids: list[str]) -> dict[str, list[str]]:
    """Sorted tag names of each of ``ids`` (none: an empty list), read with one join for those
    items only, never the whole tags table."""
    found = await agg.cache.get_tag_names_for_items(list(dict.fromkeys(ids)))
    return {i: sorted(found.get(i, [])) for i in ids}


class TaskRow(TypedDict):
    """One task as every task list shows it (Today, Tasks, a project)."""

    id: str
    title: str
    status: str
    days_overdue: int
    due_at: str | None
    done: bool
    assigned_to_me: bool
    project_id: str | None
    project_name: str | None
    project_path: str | None
    source: str
    ref: str | None
    external_url: str | None
    waiting_on: int
    holds_up: int
    tag_names: list[str]
    priority: str | None
    assignee: str | None
    updated_at: str


def task_row(
    row: dict[str, Any],
    *,
    graph: Graph,
    projects: Mapping[str, Mapping[str, Any]],
    tags: dict[str, list[str]],
    now: datetime,
    priorities: dict[str, str],
) -> TaskRow:
    item_id = str(row["id"])
    project_id = str(row["project_id"] or "")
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
        "project_name": str(projects[project_id]["name"]) if project_id in projects else None,
        "project_path": project_path(project_id, projects) if project_id in projects else None,
        "source": row["source"],
        "ref": row_ref(row),
        "external_url": row["external_url"] or None,
        "waiting_on": waiting,
        "holds_up": holds_up,
        "tag_names": tags.get(item_id, []),
        "priority": priorities.get(item_id),
        "assignee": row_assignee(row),
        "updated_at": row["updated_at"],
    }


def project_chain(pid: str, projects: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The project's id and its ancestors' ids, innermost first, as far as ``projects`` holds
    them; stops at a cycle."""
    chain: list[str] = []
    at: str | None = pid
    while at and at in projects and at not in chain:
        chain.append(at)
        parent = projects[at]["parent_id"]
        at = str(parent) if parent else None
    return chain


def project_path(
    pid: str, projects: Mapping[str, Mapping[str, Any]], separator: str = PATH_SEPARATOR
) -> str:
    """The project's name after its ancestors' names, as pickers show it; stops at a cycle."""
    chain = project_chain(pid, projects)
    return separator.join(str(projects[at]["name"]) for at in reversed(chain))
