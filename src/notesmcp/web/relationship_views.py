"""View models for the Tree and Map pages, built from a relationship ``Graph``."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from notesmcp.core.relationships import (
    Graph,
    Node,
    Progress,
    children_of,
    downstream,
    longest_waiting_chain,
    open_blockers,
    progress,
    roots,
    upstream,
)

__all__ = [
    "MapData",
    "TreeRow",
    "TreeView",
    "build_map_data",
    "build_tree_view",
]

# Parents with more children than this start collapsed on the Map so big projects stay legible.
MAP_COLLAPSE_THRESHOLD = 12


@dataclass(slots=True)
class TreeRow:
    node: Node
    progress: Progress
    waits_on: int
    holds_up: int
    overdue: bool
    needs_attention: bool
    children: list[TreeRow] = field(default_factory=list)


@dataclass(slots=True, frozen=True)
class TreeView:
    roots: list[TreeRow]
    standalone: list[TreeRow]
    total: int


def _is_overdue(node: Node, now: datetime) -> bool:
    return not node.done and node.due_at is not None and node.due_at < now


def build_tree_view(graph: Graph, *, now: datetime, attention_only: bool = False) -> TreeView:
    """Nested outline of the whole graph.

    Items with children form the trees; childless parentless items are grouped as "standalone".
    ``attention_only`` keeps only items that are overdue or blocked, plus their ancestors.
    """
    holds_up_count: dict[str, int] = {}
    for blocker, blocked in graph.blocks:
        if not graph.nodes[blocked].done and not graph.nodes[blocker].done:
            holds_up_count[blocker] = holds_up_count.get(blocker, 0) + 1

    placed: set[str] = set()

    def row(node: Node, path: frozenset[str]) -> TreeRow:
        placed.add(node.id)
        kids = [
            row(child, path | {node.id})
            for child in children_of(graph, node.id)
            if child.id not in path and child.id != node.id
        ]
        waits = len(open_blockers(graph, node.id))
        overdue = _is_overdue(node, now)
        own_attention = not node.done and (overdue or waits > 0)
        if attention_only:
            kids = [k for k in kids if k.needs_attention]
        return TreeRow(
            node=node,
            progress=progress(graph, node.id, now=now),
            waits_on=waits,
            holds_up=holds_up_count.get(node.id, 0),
            overdue=overdue,
            needs_attention=own_attention or any(k.needs_attention for k in kids),
            children=kids,
        )

    top = [row(n, frozenset()) for n in roots(graph)]
    # Items only reachable through a parent cycle: surface them rather than dropping them.
    for node in sorted(graph.nodes.values(), key=lambda n: n.id):
        if node.id not in placed:
            top.append(row(node, frozenset()))
    if attention_only:
        top = [r for r in top if r.needs_attention]
    trees = [r for r in top if r.children]
    standalone = [r for r in top if not r.children]
    return TreeView(roots=trees, standalone=standalone, total=len(graph.nodes))


@dataclass(slots=True, frozen=True)
class MapData:
    """JSON-serialisable payload the Map page draws client-side."""

    nodes: list[dict[str, object]]
    blocks: list[list[str]]
    related: list[list[str]]
    upstream: dict[str, list[str]]
    downstream: dict[str, list[str]]
    longest_chain: list[dict[str, str]]
    collapsed: list[str]


def build_map_data(
    graph: Graph, *, now: datetime, related: list[tuple[str, str]] | None = None
) -> MapData:
    """Server-side layout inputs: nesting, blocks edges, trace sets and the longest wait."""
    nodes: list[dict[str, object]] = []
    collapsed: list[str] = []
    for node in sorted(graph.nodes.values(), key=lambda n: n.id):
        kids = children_of(graph, node.id)
        prog = progress(graph, node.id, now=now)
        blocked = not node.done and bool(open_blockers(graph, node.id))
        nodes.append(
            {
                "id": node.id,
                "title": node.title,
                "parent": node.parent_id if node.parent_id in graph.nodes else None,
                "done": node.done,
                "overdue": _is_overdue(node, now),
                "blocked": blocked,
                "placeholder": node.is_placeholder,
                "source": node.source,
                "children": len(kids),
                "progress": [prog.done, prog.total],
            }
        )
        if len(kids) > MAP_COLLAPSE_THRESHOLD:
            collapsed.append(node.id)
    chain = longest_waiting_chain(graph)
    linked = {i for edge in graph.blocks for i in edge}
    return MapData(
        nodes=nodes,
        blocks=[[a, b] for a, b in sorted(graph.blocks)],
        related=[[a, b] for a, b in (related or []) if a in graph.nodes and b in graph.nodes],
        upstream={i: [u.id for u in upstream(graph, i)] for i in sorted(linked)},
        downstream={i: [d.id for d in downstream(graph, i)] for i in sorted(linked)},
        longest_chain=[{"id": n.id, "title": n.title} for n in chain],
        collapsed=collapsed,
    )
