"""Value types shared by the unified cache and its mixins."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from notesmcp.core.filtering import SearchFilters
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION  # noqa: F401

# SQLite treats a negative LIMIT as "no limit": for sets that must be exact (assigned-to-me).
NO_LIMIT = -1


def search_filters_sql(filters: SearchFilters, prefix: str = "") -> tuple[list[str], list[Any]]:
    """``AND`` clauses and parameters; ``prefix`` qualifies columns (``"items."``)."""
    p = prefix
    clauses: list[str] = []
    params: list[Any] = []
    if filters.is_task is not None:
        clauses.append(f"{p}is_task = ?")
        params.append(int(filters.is_task))
    if filters.done is not None:
        clauses.append(f"{p}done = ?")
        params.append(int(filters.done))
    if filters.no_project:
        clauses.append(f"{p}project_id IS NULL")
    if filters.assigned_to_me is not None:
        clauses.append(f"{p}assigned_to_me = ?")
        params.append(int(filters.assigned_to_me))
    if filters.ready_only:
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
            f"WHERE d.blocked_id = {p}id AND (b.done = 0 OR b.archived = 1))"
        )
    if filters.blocked:
        clauses.append(
            "EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
            f"WHERE d.blocked_id = {p}id AND b.done = 0 AND b.archived = 0)"
        )
    if filters.updated_before is not None:
        clauses.append(f"{p}updated_at < ?")
        params.append(filters.updated_before.isoformat())
    if filters.project_name:
        clauses.append(f"{p}project_id IN (SELECT id FROM projects WHERE name = ? COLLATE NOCASE)")
        params.append(filters.project_name)
    for tag in filters.tags:
        clauses.append(
            "EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id = it.tag_id "
            f"WHERE it.item_id = {p}id AND t.name = ? COLLATE NOCASE)"
        )
        params.append(tag)
    if filters.assignee:
        clauses.append(
            f"(json_valid({p}raw_payload) AND lower("
            f"COALESCE(json_extract({p}raw_payload, '$.assignee.displayName'), '') || ' ' || "
            f"COALESCE(json_extract({p}raw_payload, '$.assignee.uniqueName'), '')) LIKE ?)"
        )
        params.append(f"%{filters.assignee.lower()}%")
    if filters.item_type:
        clauses.append(
            f"(json_valid({p}raw_payload) AND "
            f"lower(json_extract({p}raw_payload, '$.work_item_type')) = ?)"
        )
        params.append(filters.item_type.lower())
    if filters.state:
        clauses.append(
            f"(json_valid({p}raw_payload) AND lower(json_extract({p}raw_payload, '$.state')) = ?)"
        )
        params.append(filters.state.lower())
    if filters.overdue_before is not None:
        clauses.append(f"({p}done = 0 AND {p}due_at IS NOT NULL AND {p}due_at < ?)")
        params.append(filters.overdue_before.isoformat())
    if filters.due_from is not None:
        clauses.append(f"{p}due_at >= ?")
        params.append(filters.due_from.isoformat())
    if filters.due_until is not None:
        clauses.append(f"{p}due_at < ?")
        params.append(filters.due_until.isoformat())
    if filters.no_due:
        clauses.append(f"{p}due_at IS NULL")
    if filters.snoozed_after is not None:
        clauses.append(f"({p}snoozed_until IS NOT NULL AND {p}snoozed_until > ?)")
        params.append(filters.snoozed_after.isoformat())
    return clauses, params


@dataclass(slots=True, frozen=True)
class FtsStatus:
    """Whether the full-text index covers every item row."""

    items: int
    indexed: int

    @property
    def in_sync(self) -> bool:
        return self.items == self.indexed


@dataclass(slots=True, frozen=True)
class ItemTally:
    """Per-group item counts computed in SQL."""

    total: int
    open_all: int
    open_tasks: int
    done: int
