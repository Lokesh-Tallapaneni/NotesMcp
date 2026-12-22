"""The Tree and Map pages."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class GraphNodeResponse(WireModel):
    """A live item with its parent and status (the Tree and Map pages)."""

    id: str
    title: str
    status: str
    due_at: str | None
    days_overdue: int
    source: str
    ref: str | None
    parent_id: str | None
    waiting_on: int
    is_task: bool
    project_id: str | None


class GraphViewResponse(PageFields):
    """Items by id, a page at a time; ``blocks`` are the edges whose blocker is on this page."""

    items: list[GraphNodeResponse]
    # Each edge is [blocker id, blocked id].
    blocks: list[list[str]]


class MapNodeResponse(WireModel):
    """An item on a dependency edge, compact."""

    id: str
    title: str
    status: str
    due_at: str | None
    days_overdue: int
    waiting_on: int
    project_id: str | None
    source: str


class MapViewResponse(WireModel):
    view: str
    nodes: list[MapNodeResponse]
    blocks: list[list[str]]
    total: int


class MapClusterResponse(WireModel):
    """One project's share of the Map, for graphs too big to draw as one board."""

    project_id: str | None
    name: str
    path: str
    nodes: int
    open: int
    blocked: int
    overdue: int


class MapClustersResponse(WireModel):
    view: str
    total: int
    threshold: int
    clusters: list[MapClusterResponse]


class TreeBriefResponse(WireModel):
    id: str
    title: str


class TreeNodeResponse(WireModel):
    id: str
    title: str
    status: str
    is_task: bool
    due_at: str | None
    days_overdue: int
    source: str
    ref: str | None
    children: int
    done_below: int
    total_below: int
    waits_on: list[TreeBriefResponse]
    holds_up: list[TreeBriefResponse]
    waits_on_count: int
    holds_up_count: int
    # Under a search (q): a match lies further down, so the page opens this row.
    match_below: bool


class TreeLevelResponse(PageFields):
    """One level of the parent/child tree, a page at a time."""

    parent_id: str | None
    loose: bool
    loose_total: int | None
    items: list[TreeNodeResponse]
