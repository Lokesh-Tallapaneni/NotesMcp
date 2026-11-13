"""Pure relationship queries: hierarchy, roll-up progress and dependency chains.

Operates on an in-memory ``Graph`` snapshot so every query is deterministic and cycle-safe.
Cycles in provider data are reported by ``find_dependency_cycles`` / ``find_parent_cycles``
and never raise or loop.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

__all__ = [
    "Graph",
    "ItemRelationships",
    "Node",
    "Progress",
    "TreeNode",
    "build_tree",
    "children_of",
    "downstream",
    "find_dependency_cycles",
    "find_parent_cycles",
    "item_relationships",
    "longest_waiting_chain",
    "open_blockers",
    "progress",
    "root_blockers",
    "roots",
    "upstream",
    "would_create_parent_cycle",
]


@dataclass(slots=True, frozen=True)
class Node:
    """Minimal item view needed for relationship queries."""

    id: str
    title: str = ""
    done: bool = False
    due_at: datetime | None = None
    parent_id: str | None = None
    source: str = "local"
    external_url: str | None = None
    is_placeholder: bool = False


@dataclass(slots=True, frozen=True)
class Graph:
    """Items plus ``(blocker_id, blocked_id)`` dependency edges."""

    nodes: Mapping[str, Node]
    blocks: frozenset[tuple[str, str]] = field(default_factory=frozenset)
    # Sorted blocker ids per blocked item, and the reverse; built once so lookups are O(1).
    _blockers: dict[str, tuple[str, ...]] = field(init=False, repr=False, compare=False)
    _blocked: dict[str, tuple[str, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        blockers: dict[str, list[str]] = {}
        blocked: dict[str, list[str]] = {}
        for blocker, blocked_id in self.blocks:
            blockers.setdefault(blocked_id, []).append(blocker)
            blocked.setdefault(blocker, []).append(blocked_id)
        object.__setattr__(self, "_blockers", {k: tuple(sorted(v)) for k, v in blockers.items()})
        object.__setattr__(self, "_blocked", {k: tuple(sorted(v)) for k, v in blocked.items()})

    def blockers_of(self, item_id: str) -> tuple[str, ...]:
        """Ids of the items that directly block ``item_id``, sorted."""
        return self._blockers.get(item_id, ())

    def blocked_by(self, item_id: str) -> tuple[str, ...]:
        """Ids of the items ``item_id`` directly blocks, sorted."""
        return self._blocked.get(item_id, ())

    @classmethod
    def build(cls, nodes: Iterable[Node], blocks: Iterable[tuple[str, str]]) -> Graph:
        by_id = {n.id: n for n in nodes}
        edges = frozenset((a, b) for a, b in blocks if a in by_id and b in by_id)
        return cls(nodes=by_id, blocks=edges)


@dataclass(slots=True, frozen=True)
class Progress:
    done: int
    total: int
    overdue: int


@dataclass(slots=True, frozen=True)
class TreeNode:
    node: Node
    progress: Progress
    children: tuple[TreeNode, ...]


def children_of(graph: Graph, item_id: str) -> list[Node]:
    """Direct children, oldest-id first for a stable order."""
    kids = [n for n in graph.nodes.values() if n.parent_id == item_id]
    return sorted(kids, key=lambda n: n.id)


def roots(graph: Graph) -> list[Node]:
    """Items with no (known) parent."""
    found = [
        n for n in graph.nodes.values() if n.parent_id is None or n.parent_id not in graph.nodes
    ]
    return sorted(found, key=lambda n: n.id)


def would_create_parent_cycle(graph: Graph, item_id: str, parent_id: str) -> bool:
    """True if making ``parent_id`` the parent of ``item_id`` loops back to ``item_id``."""
    seen: set[str] = set()
    cursor: str | None = parent_id
    while cursor is not None and cursor not in seen:
        if cursor == item_id:
            return True
        seen.add(cursor)
        node = graph.nodes.get(cursor)
        cursor = node.parent_id if node else None
    return False


def _descendants(graph: Graph, item_id: str) -> list[Node]:
    out: list[Node] = []
    seen = {item_id}
    stack = [item_id]
    while stack:
        for child in children_of(graph, stack.pop()):
            if child.id not in seen:
                seen.add(child.id)
                out.append(child)
                stack.append(child.id)
    return out


def progress(graph: Graph, item_id: str, *, now: datetime) -> Progress:
    """Roll-up over every real (non-placeholder) descendant of ``item_id``."""
    kids = [n for n in _descendants(graph, item_id) if not n.is_placeholder]
    done = sum(1 for n in kids if n.done)
    overdue = sum(1 for n in kids if not n.done and n.due_at is not None and n.due_at < now)
    return Progress(done=done, total=len(kids), overdue=overdue)


def build_tree(graph: Graph, root_id: str, *, now: datetime) -> TreeNode:
    """Nested tree under ``root_id`` with roll-up progress on every node."""

    def walk(node_id: str, path: frozenset[str]) -> TreeNode:
        kids = tuple(
            walk(child.id, path | {node_id})
            for child in children_of(graph, node_id)
            if child.id not in path and child.id != node_id
        )
        return TreeNode(
            node=graph.nodes[node_id], progress=progress(graph, node_id, now=now), children=kids
        )

    return walk(root_id, frozenset())


def open_blockers(graph: Graph, item_id: str) -> list[Node]:
    """Direct blockers that are not done."""
    return [graph.nodes[i] for i in graph.blockers_of(item_id) if not graph.nodes[i].done]


def _reach(graph: Graph, item_id: str, *, forward: bool) -> list[Node]:
    out: list[Node] = []
    seen = {item_id}
    stack = [item_id]
    while stack:
        cur = stack.pop()
        for nid in graph.blocked_by(cur) if forward else graph.blockers_of(cur):
            if nid not in seen:
                seen.add(nid)
                out.append(graph.nodes[nid])
                stack.append(nid)
    return out


def upstream(graph: Graph, item_id: str) -> list[Node]:
    """Everything that must finish before ``item_id`` (transitive blockers)."""
    return _reach(graph, item_id, forward=False)


def downstream(graph: Graph, item_id: str) -> list[Node]:
    """Everything ``item_id`` holds up (transitive blocked items)."""
    return _reach(graph, item_id, forward=True)


def longest_waiting_chain(graph: Graph) -> list[Node]:
    """Longest path of not-done items linked by blocks edges, blocker first.

    Edges that would revisit an item already on the current path are ignored, so a dependency
    cycle shortens the chain instead of looping.
    """
    open_ids = {i for i, n in graph.nodes.items() if not n.done}
    nxt: dict[str, list[str]] = {i: [] for i in open_ids}
    for a, b in sorted(graph.blocks):
        if a in open_ids and b in open_ids:
            nxt[a].append(b)

    best: list[str] = []
    memo: dict[str, list[str]] = {}

    def longest_from(node_id: str, path: frozenset[str]) -> list[str]:
        if node_id in memo and not path & set(memo[node_id]):
            return memo[node_id]
        tail: list[str] = []
        for child in nxt[node_id]:
            if child in path or child == node_id:
                continue
            cand = longest_from(child, path | {node_id})
            if len(cand) > len(tail):
                tail = cand
        result = [node_id, *tail]
        memo[node_id] = result
        return result

    for start in sorted(open_ids):
        chain = longest_from(start, frozenset())
        if len(chain) > len(best):
            best = chain
    return [graph.nodes[i] for i in best] if len(best) > 1 else []


def _strongly_connected(adjacency: Mapping[str, list[str]]) -> list[list[str]]:
    """Tarjan SCC, iterative; returns components with more than one node or a self-loop."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    counter = 0
    for root in sorted(adjacency):
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, child_pos = work.pop()
            if child_pos == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            children = adjacency[node]
            recursed = False
            for pos in range(child_pos, len(children)):
                child = children[pos]
                if child not in index:
                    work.append((node, pos + 1))
                    work.append((child, 0))
                    recursed = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if recursed:
                continue
            if low[node] == index[node]:
                comp: list[str] = []
                while True:
                    top = stack.pop()
                    on_stack.discard(top)
                    comp.append(top)
                    if top == node:
                        break
                if len(comp) > 1 or node in adjacency[node]:
                    result.append(sorted(comp))
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
    return sorted(result)


def find_dependency_cycles(graph: Graph) -> list[list[str]]:
    """Groups of item ids that block each other in a loop."""
    adjacency: dict[str, list[str]] = {i: [] for i in graph.nodes}
    for a, b in sorted(graph.blocks):
        adjacency[a].append(b)
    return _strongly_connected(adjacency)


def find_parent_cycles(graph: Graph) -> list[list[str]]:
    """Groups of item ids whose parent links loop."""
    adjacency: dict[str, list[str]] = {i: [] for i in graph.nodes}
    for node in graph.nodes.values():
        if node.parent_id in graph.nodes:
            adjacency[node.id].append(str(node.parent_id))
    return _strongly_connected(adjacency)


@dataclass(slots=True, frozen=True)
class ItemRelationships:
    """Everything the UI and agents need to explain where an item sits."""

    item: Node
    ancestors: tuple[Node, ...]
    children: tuple[tuple[Node, Progress], ...]
    progress: Progress
    waits_on: tuple[Node, ...]
    holds_up: tuple[Node, ...]
    root_blockers: tuple[Node, ...]

    @property
    def is_blocked(self) -> bool:
        return bool(self.waits_on)


def _ancestors(graph: Graph, item_id: str) -> list[Node]:
    out: list[Node] = []
    seen = {item_id}
    cursor = graph.nodes[item_id].parent_id
    while cursor is not None and cursor in graph.nodes and cursor not in seen:
        seen.add(cursor)
        out.append(graph.nodes[cursor])
        cursor = graph.nodes[cursor].parent_id
    out.reverse()
    return out


def root_blockers(graph: Graph, item_id: str) -> list[Node]:
    """Open upstream items that are not themselves waiting on anything: the real holdups."""
    open_upstream = [n for n in upstream(graph, item_id) if not n.done]
    return [n for n in open_upstream if not open_blockers(graph, n.id)]


def item_relationships(graph: Graph, item_id: str, *, now: datetime) -> ItemRelationships:
    """Parent chain, children with progress, direct waits-on/holds-up and root blockers."""
    node = graph.nodes[item_id]
    kids = tuple((c, progress(graph, c.id, now=now)) for c in children_of(graph, item_id))
    holds_up = [graph.nodes[b] for b in graph.blocked_by(item_id) if not graph.nodes[b].done]
    return ItemRelationships(
        item=node,
        ancestors=tuple(_ancestors(graph, item_id)),
        children=kids,
        progress=progress(graph, item_id, now=now),
        waits_on=tuple(open_blockers(graph, item_id)),
        holds_up=tuple(holds_up),
        root_blockers=tuple(root_blockers(graph, item_id)),
    )
