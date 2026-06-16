"""Frozen domain value objects and query parameter container."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from notesmcp.core.ids import ItemId, ProjectId, TagId


@dataclass(slots=True, frozen=True)
class Item:
    """A note or task in the system."""

    id: ItemId
    title: str
    body: str
    is_task: bool
    done: bool
    done_at: datetime | None
    due_at: datetime | None
    snoozed_until: datetime | None
    project_id: ProjectId | None
    tag_ids: frozenset[TagId]
    created_at: datetime
    updated_at: datetime
    archived: bool


@dataclass(slots=True, frozen=True)
class Project:
    """A container that groups related items."""

    id: ProjectId
    name: str
    parent_id: ProjectId | None
    archived: bool
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True, frozen=True)
class Tag:
    """A label that can be applied to items."""

    id: TagId
    name: str


@dataclass(slots=True, frozen=True)
class Dependency:
    """Directed blocker → blocked relationship between two tasks."""

    blocker_id: ItemId
    blocked_id: ItemId


OrderBy = Literal["created", "updated", "due", "title"]
Order = Literal["asc", "desc"]
LinkType = Literal["related_to", "implements", "references", "duplicates"]
LINK_TYPES: frozenset[str] = frozenset(("related_to", "implements", "references", "duplicates"))


@dataclass(slots=True, frozen=True)
class ItemLink:
    """Directed semantic link between two items."""

    from_item_id: ItemId
    to_item_id: ItemId
    link_type: LinkType
    created_at: datetime


@dataclass(slots=True, frozen=True)
class ItemQuery:
    """Parameters for filtering and paginating items."""

    project_id: ProjectId | None = None
    tag_ids: frozenset[TagId] = field(default_factory=frozenset)
    is_task: bool | None = None
    done: bool | None = None
    due_before: datetime | None = None
    due_after: datetime | None = None
    include_snoozed: bool = False
    include_archived: bool = False
    ready_only: bool = False
    limit: int = 100
    offset: int = 0
    order_by: OrderBy = "updated"
    order: Order = "desc"
