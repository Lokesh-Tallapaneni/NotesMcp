"""Value types shared by the unified cache and its mixins."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION  # noqa: F401

# SQLite treats a negative LIMIT as "no limit": for sets that must be exact (assigned-to-me).
NO_LIMIT = -1


@dataclass(slots=True, frozen=True)
class SearchFilters:
    """Structured constraints applied inside a search (a console scope, or ``is:open #tag`` ...)."""

    is_task: bool | None = None
    done: bool | None = None
    no_project: bool = False
    assigned_to_me: bool | None = None
    ready_only: bool = False
    updated_before: datetime | None = None
    project_name: str | None = None
    tags: tuple[str, ...] = ()
    blocked: bool = False
    assignee: str | None = None
    item_type: str | None = None
    state: str | None = None
    overdue_before: datetime | None = None
    due_from: datetime | None = None
    due_until: datetime | None = None
    no_due: bool = False
    snoozed_after: datetime | None = None

    def merge(self, other: SearchFilters | None) -> SearchFilters:
        """Combine two filter sets; where both set a value, ``other`` wins."""
        if other is None:
            return self
        merged: dict[str, Any] = {}
        for name in self.__dataclass_fields__:
            mine, theirs = getattr(self, name), getattr(other, name)
            if name == "tags":
                merged[name] = tuple(dict.fromkeys((*mine, *theirs)))
            elif isinstance(mine, bool):
                merged[name] = mine or theirs
            else:
                merged[name] = theirs if theirs is not None else mine
        return SearchFilters(**merged)

    def sql(self, prefix: str = "") -> tuple[list[str], list[Any]]:
        """``AND`` clauses and parameters; ``prefix`` qualifies columns (``"items."``)."""
        p = prefix
        clauses: list[str] = []
        params: list[Any] = []
        if self.is_task is not None:
            clauses.append(f"{p}is_task = ?")
            params.append(int(self.is_task))
        if self.done is not None:
            clauses.append(f"{p}done = ?")
            params.append(int(self.done))
        if self.no_project:
            clauses.append(f"{p}project_id IS NULL")
        if self.assigned_to_me is not None:
            clauses.append(f"{p}assigned_to_me = ?")
            params.append(int(self.assigned_to_me))
        if self.ready_only:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                f"WHERE d.blocked_id = {p}id AND (b.done = 0 OR b.archived = 1))"
            )
        if self.blocked:
            clauses.append(
                "EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
                f"WHERE d.blocked_id = {p}id AND b.done = 0 AND b.archived = 0)"
            )
        if self.updated_before is not None:
            clauses.append(f"{p}updated_at < ?")
            params.append(self.updated_before.isoformat())
        if self.project_name:
            clauses.append(
                f"{p}project_id IN (SELECT id FROM projects WHERE name = ? COLLATE NOCASE)"
            )
            params.append(self.project_name)
        for tag in self.tags:
            clauses.append(
                "EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id = it.tag_id "
                f"WHERE it.item_id = {p}id AND t.name = ? COLLATE NOCASE)"
            )
            params.append(tag)
        if self.assignee:
            clauses.append(
                f"(json_valid({p}raw_payload) AND lower("
                f"COALESCE(json_extract({p}raw_payload, '$.assignee.displayName'), '') || ' ' || "
                f"COALESCE(json_extract({p}raw_payload, '$.assignee.uniqueName'), '')) LIKE ?)"
            )
            params.append(f"%{self.assignee.lower()}%")
        if self.item_type:
            clauses.append(
                f"(json_valid({p}raw_payload) AND "
                f"lower(json_extract({p}raw_payload, '$.work_item_type')) = ?)"
            )
            params.append(self.item_type.lower())
        if self.state:
            clauses.append(
                f"(json_valid({p}raw_payload) AND "
                f"lower(json_extract({p}raw_payload, '$.state')) = ?)"
            )
            params.append(self.state.lower())
        if self.overdue_before is not None:
            clauses.append(f"({p}done = 0 AND {p}due_at IS NOT NULL AND {p}due_at < ?)")
            params.append(self.overdue_before.isoformat())
        if self.due_from is not None:
            clauses.append(f"{p}due_at >= ?")
            params.append(self.due_from.isoformat())
        if self.due_until is not None:
            clauses.append(f"{p}due_at < ?")
            params.append(self.due_until.isoformat())
        if self.no_due:
            clauses.append(f"{p}due_at IS NULL")
        if self.snoozed_after is not None:
            clauses.append(f"({p}snoozed_until IS NOT NULL AND {p}snoozed_until > ?)")
            params.append(self.snoozed_after.isoformat())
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
