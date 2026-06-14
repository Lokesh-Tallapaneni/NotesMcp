from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item

ActivityKind = Literal["created", "completed", "archived", "edited"]


@dataclass(frozen=True, slots=True)
class ActivityEvent:
    kind: ActivityKind
    item_id: ItemId
    title: str
    occurred_at: datetime


@dataclass(slots=True, frozen=True)
class ItemView:
    """Expanded form of Item with names instead of just IDs."""

    item: Item
    project_name: str | None
    tag_names: tuple[str, ...]
    blockers: tuple[ItemId, ...]
    blocked_by: tuple[ItemId, ...]


@dataclass(slots=True, frozen=True)
class TodayBuckets:
    overdue: tuple[Item, ...]
    due_today: tuple[Item, ...]
    snoozed_waking_today: tuple[Item, ...]
    recently_done: tuple[Item, ...]


@dataclass(slots=True, frozen=True)
class ReviewBuckets:
    created: tuple[Item, ...]
    completed: tuple[Item, ...]
    still_open: tuple[Item, ...]
    stale: tuple[Item, ...]
