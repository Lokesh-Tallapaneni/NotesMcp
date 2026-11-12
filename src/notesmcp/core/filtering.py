"""Structured constraints applied inside a search, independent of how a store evaluates them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

__all__ = ["SearchFilters"]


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
