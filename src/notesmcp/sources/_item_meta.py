"""The ``raw_payload`` keys the cache's search, assignee, state and type filters read.

``cache/_search.py``, ``cache/_types.py`` and ``cache/_aggregates.py`` read
``$.assignee.displayName``, ``$.assignee.uniqueName``, ``$.state`` and ``$.work_item_type``. A
source writes them through ``ItemMeta`` so its items match those filters with no cache edit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

RESERVED_KEYS = ("assignee", "state", "work_item_type")


@dataclass(frozen=True, slots=True, kw_only=True)
class Person:
    """A person as the filters match them: a shown name and a stable login or email."""

    display_name: str | None
    unique_name: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemMeta:
    """What a source knows about an item's assignee, state and type."""

    assignee: Person | None = None
    state: str | None = None
    item_type: str | None = None

    def payload(self) -> dict[str, Any]:
        """The reserved keys for the set values; a provider adds its own display fields after."""
        out: dict[str, Any] = {}
        if self.state:
            out["state"] = self.state
        if self.assignee is not None and (self.assignee.display_name or self.assignee.unique_name):
            out["assignee"] = {
                "displayName": self.assignee.display_name,
                "uniqueName": self.assignee.unique_name,
            }
        if self.item_type:
            out["work_item_type"] = self.item_type
        return out


__all__ = ["RESERVED_KEYS", "ItemMeta", "Person"]
