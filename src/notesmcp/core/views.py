from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, get_args

from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item, Order, OrderBy

ActivityKind = Literal["created", "completed", "archived", "edited"]


def classify_activity(item: Item) -> tuple[ActivityKind, datetime]:
    """Classify an item's latest activity (archived > completed > edited > created)."""
    if item.archived:
        return "archived", item.updated_at
    if item.is_task and item.done and item.done_at is not None:
        return "completed", item.done_at
    if item.updated_at > item.created_at:
        return "edited", item.updated_at
    return "created", item.created_at


@dataclass(frozen=True, slots=True)
class SearchHit:
    """A search result: the matched item plus a highlighted excerpt.

    ``snippet`` uses ``[`` / ``]`` to mark matched terms; it is empty when
    the match came from the non-FTS LIKE fallback.
    """

    item: Item
    snippet: str


@dataclass(frozen=True, slots=True)
class ActivityEvent:
    kind: ActivityKind
    item_id: ItemId
    title: str
    occurred_at: datetime
    actor: str | None = None  # label of the API key (or "local") that last changed the item


@dataclass(slots=True, frozen=True)
class ItemView:
    """Expanded form of Item with names instead of just IDs."""

    item: Item
    project_name: str | None
    tag_names: tuple[str, ...]
    blockers: tuple[ItemId, ...]


TodayBucket = Literal[
    "overdue", "due_today", "snoozed_waking_today", "recently_done", "planned_today"
]
TODAY_BUCKETS: tuple[TodayBucket, ...] = get_args(TodayBucket)
ReviewBucket = Literal["created", "completed", "still_open", "stale"]
REVIEW_BUCKETS: tuple[ReviewBucket, ...] = get_args(ReviewBucket)

# How each Today and Review bucket is ordered; its cursor resumes after a row in this order.
BUCKET_ORDER: Mapping[str, tuple[OrderBy, Order]] = {
    "overdue": ("due", "asc"),
    "due_today": ("due", "asc"),
    "snoozed_waking_today": ("updated", "desc"),
    "recently_done": ("updated", "desc"),
    "planned_today": ("updated", "desc"),
    "created": ("created", "desc"),
    "completed": ("updated", "desc"),
    "still_open": ("updated", "desc"),
    "stale": ("updated", "asc"),
}


@dataclass(slots=True, frozen=True)
class TodayBuckets:
    overdue: tuple[Item, ...]
    due_today: tuple[Item, ...]
    snoozed_waking_today: tuple[Item, ...]
    recently_done: tuple[Item, ...]
    # Open tasks planned for today (or a day that slipped past) with no deadline pulling them in.
    planned_today: tuple[Item, ...] = ()


@dataclass(slots=True, frozen=True)
class ReviewBuckets:
    created: tuple[Item, ...]
    completed: tuple[Item, ...]
    still_open: tuple[Item, ...]
    stale: tuple[Item, ...]
    # Exact bucket sizes when the lists above were cut short; None means the lists are whole.
    totals: Mapping[str, int] | None = None
