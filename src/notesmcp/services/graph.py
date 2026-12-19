"""Graph read model for the Tree and Map pages."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError
from notesmcp.core.relationships import open_blockers
from notesmcp.core.wikilinks import plain_title
from notesmcp.services._shared import (
    days_overdue,
    item_ref,
    project_path,
    task_status,
)
from notesmcp.services.pagination import (
    PageFields,
    clip_limit,
    item_cursor,
    paged_window,
    query_fingerprint,
    read_item_cursor,
)

GRAPH_PAGE_MAX = 2_000


class GraphView(PageFields):
    items: list[dict[str, Any]]
    blocks: list[list[str]]
    total: int | None


class MapView(TypedDict):
    view: str
    nodes: list[dict[str, Any]]
    blocks: list[list[str]]
    total: int


class MapClusters(TypedDict):
    view: str
    total: int
    threshold: int
    clusters: list[dict[str, Any]]


class TreeLevel(PageFields):
    parent_id: str | None
    loose: bool
    loose_total: int | None
    items: list[dict[str, Any]]
    total: int


async def graph_view(
    agg: AggregatorService, *, limit: int = GRAPH_PAGE_MAX, cursor: str | None = None
) -> GraphView:
    """Live items with parent and status, by id, a page at a time.

    Each page carries the dependency edges whose blocker is on it, so every edge comes once.
    """
    now = agg.local_day.now()
    rows, edges, graph = await agg.relationship_snapshot()
    size, fingerprint = clip_limit(limit, GRAPH_PAGE_MAX), query_fingerprint("graph")
    page = paged_window(sorted(rows, key=lambda r: str(r["id"])), cursor, size, fingerprint)
    nodes = []
    for r in page.window:
        item_id = str(r["id"])
        waiting = len(open_blockers(graph, item_id))
        status = "placeholder" if r["is_placeholder"] else task_status(r, waiting, now)
        nodes.append(
            {
                "id": item_id,
                "title": r["title"],
                "status": status,
                "due_at": r["due_at"],
                "days_overdue": days_overdue(r, now),
                "source": r["source"],
                "ref": item_ref(str(r["source"]), r["external_id"], r.get("number")),
                "parent_id": r["parent_item_id"],
                "waiting_on": waiting,
                "is_task": bool(r["is_task"]),
                "project_id": r["project_id"],
            }
        )
    shown = {node["id"] for node in nodes}
    return {
        "items": nodes,
        "blocks": [list(e) for e in edges if str(e[0]) in shown],
        "next_cursor": page.next_cursor,
        "limit": page.limit,
        "total": page.total,
    }


# Above this many map items, clients show one card per project instead of a single board.
MAP_CLUSTER_THRESHOLD = 120
NO_PROJECT = "none"


async def map_view(agg: AggregatorService, *, project_id: str | None = None) -> MapView:
    """Only items with a dependency edge, compact, plus the edges between them (the Map).

    ``project_id`` keeps one project's items (``"none"`` for items without a project) plus the
    items in other projects they wait on or hold up; ``total`` counts the project's own items.
    """
    nodes, blocks = await _map_nodes(agg)
    total = len(nodes)
    if project_id is not None:
        wanted = None if project_id == NO_PROJECT else project_id
        inside = {n["id"] for n in nodes if n["project_id"] == wanted}
        total = len(inside)
        # A project's waits often cross into other projects: keep those edges and the items at
        # their far end (their project_id says they are outside), so "waits on" stays true.
        blocks = [e for e in blocks if e[0] in inside or e[1] in inside]
        keep = inside | {x for e in blocks for x in e}
        nodes = [n for n in nodes if n["id"] in keep]
    return {"view": "map", "nodes": nodes, "blocks": blocks, "total": total}


async def map_clusters(agg: AggregatorService) -> MapClusters:
    """One entry per project for the Map's items, for graphs too big to draw as one board."""
    nodes, _ = await _map_nodes(agg)
    projects = {str(p["id"]): p for p in await agg.cache.list_project_rows()}
    groups: dict[str | None, dict[str, Any]] = defaultdict(
        lambda: {"nodes": 0, "open": 0, "blocked": 0, "overdue": 0}
    )
    for n in nodes:
        g = groups[n["project_id"]]
        g["nodes"] += 1
        if n["status"] != "done":
            g["open"] += 1
        if n["waiting_on"]:
            g["blocked"] += 1
        if n["status"] == "overdue":
            g["overdue"] += 1
    clusters = [
        {
            "project_id": pid,
            "name": str(projects[pid]["name"]) if pid in projects else "No project",
            "path": project_path(pid, projects) if pid in projects else "No project",
            **figures,
        }
        for pid, figures in groups.items()
    ]
    clusters.sort(key=lambda c: (-c["blocked"], -c["nodes"], c["path"].lower()))
    return {
        "view": "clusters",
        "total": len(nodes),
        "threshold": MAP_CLUSTER_THRESHOLD,
        "clusters": clusters,
    }


async def _map_nodes(agg: AggregatorService) -> tuple[list[dict[str, Any]], list[list[str]]]:
    """Compact nodes for every live item on a dependency edge, and those edges."""
    now = agg.local_day.now()
    rows, edges, graph = await agg.relationship_snapshot()
    linked = {e[0] for e in edges} | {e[1] for e in edges}
    nodes = []
    for r in rows:
        item_id = str(r["id"])
        if item_id not in linked:
            continue
        waiting = len(open_blockers(graph, item_id))
        nodes.append(
            {
                "id": item_id,
                "title": r["title"],
                "status": "placeholder" if r["is_placeholder"] else task_status(r, waiting, now),
                "due_at": r["due_at"],
                "days_overdue": days_overdue(r, now),
                "waiting_on": waiting,
                "project_id": r["project_id"],
                # Rows tag their source when two or more are enabled, as every other list does.
                "source": r["source"],
            }
        )
    present = {n["id"] for n in nodes}
    return nodes, [list(e) for e in edges if e[0] in present and e[1] in present]


TREE_PAGE = 200
TREE_PAGE_MAX = 500
_TREE_LINKS_SHOWN = 3


async def tree_level(
    agg: AggregatorService,
    *,
    parent_id: str | None = None,
    loose: bool = False,
    attention: bool = False,
    limit: int = TREE_PAGE,
    cursor: str | None = None,
    project_id: str | None = None,
    q: str | None = None,
) -> TreeLevel:
    """One level of the parent/child tree, a page at a time, with roll-ups for each row.

    Top level (no ``parent_id``): items with no parent, split into those with children and the
    "loose" ones without. ``attention`` keeps items that are overdue or waiting, or have such an
    item below them. Rows are ordered by title, then id; the cursor resumes after the last pair
    shown, so an item added or renamed between pages is neither skipped nor repeated.
    ``project_id`` keeps one project's items (``"none"`` for items without one): an item whose
    parent is in another project is a top row here, and roll-ups count only these items.
    ``q`` keeps the items whose title, read as it shows, holds every word, with their parents
    and everything under them; ``match_below`` marks a row with a match further down.
    """
    limit = clip_limit(limit, TREE_PAGE_MAX)
    words = (q or "").casefold().split()
    fingerprint = query_fingerprint("tree", parent_id, loose, attention, project_id, words)
    after = read_item_cursor(cursor, fingerprint)
    now = agg.local_day.now()
    rows, _edges, graph = await agg.relationship_snapshot()
    if project_id is not None:
        wanted = "" if project_id == NO_PROJECT else project_id
        rows = [r for r in rows if str(r["project_id"] or "") == wanted]
    by_id = {str(r["id"]): r for r in rows}
    if parent_id is not None and parent_id not in by_id:
        raise NotFoundError(f"item not found: {parent_id}")
    kids: dict[str | None, list[str]] = defaultdict(list)
    for r in rows:
        parent = str(r["parent_item_id"]) if r["parent_item_id"] else None
        kids[parent if parent in by_id else None].append(str(r["id"]))
    status: dict[str, str] = {}

    def status_of(item_id: str) -> str:
        if item_id not in status:
            r = by_id[item_id]
            waiting = len(open_blockers(graph, item_id))
            status[item_id] = "placeholder" if r["is_placeholder"] else task_status(r, waiting, now)
        return status[item_id]

    below: dict[str, tuple[int, int, bool]] = {}

    def roll_up(item_id: str) -> tuple[int, int, bool]:
        """(done below, total below, needs attention here or below), walked once per item."""
        if item_id in below:
            return below[item_id]
        below[item_id] = (0, 0, False)  # a parent cycle stops here
        done = total = 0
        hit = status_of(item_id) in ("overdue", "waiting")
        for child in kids.get(item_id, []):
            c_done, c_total, c_hit = roll_up(child)
            done += c_done + (status_of(child) == "done")
            total += c_total + 1
            hit = hit or c_hit
        below[item_id] = (done, total, hit)
        return below[item_id]

    def matches(item_id: str) -> bool:
        title = plain_title(str(by_id[item_id]["title"])).casefold()
        return all(word in title for word in words)

    found_below: dict[str, bool] = {}

    def match_below(item_id: str) -> bool:
        if item_id not in found_below:
            found_below[item_id] = False  # a parent cycle stops here
            found_below[item_id] = any(matches(c) or match_below(c) for c in kids.get(item_id, []))
        return found_below[item_id]

    def match_above(item_id: str) -> bool:
        seen = {item_id}
        parent = by_id[item_id]["parent_item_id"]
        while parent and str(parent) in by_id and str(parent) not in seen:
            if matches(str(parent)):
                return True
            seen.add(str(parent))
            parent = by_id[str(parent)]["parent_item_id"]
        return False

    def kept(item_id: str) -> bool:
        if attention and not roll_up(item_id)[2]:
            return False
        return not words or matches(item_id) or match_below(item_id) or match_above(item_id)

    if parent_id is not None:
        level = [i for i in kids.get(parent_id, []) if kept(i)]
    else:
        roots = [i for i in kids.get(None, []) if kept(i)]
        level = [i for i in roots if bool(kids.get(i)) != loose]

    def order(item_id: str) -> tuple[str, str]:
        return str(by_id[item_id]["title"]).casefold(), item_id

    level.sort(key=order)
    start = 0 if after is None else bisect_right([order(i) for i in level], after)
    page = level[start : start + limit]

    def brief(ids: list[str]) -> list[dict[str, str]]:
        open_ids = [i for i in ids if i in by_id and not by_id[i]["done"]]
        return [{"id": i, "title": str(by_id[i]["title"])} for i in open_ids[:_TREE_LINKS_SHOWN]]

    nodes = []
    for item_id in page:
        r = by_id[item_id]
        done, total, _hit = roll_up(item_id)
        waits = sorted(n.id for n in open_blockers(graph, item_id))
        holds = sorted(graph.blocked_by(item_id))
        nodes.append(
            {
                "id": item_id,
                "title": r["title"],
                "status": status_of(item_id),
                "is_task": bool(r["is_task"]),
                "due_at": r["due_at"],
                "days_overdue": days_overdue(r, now),
                "source": r["source"],
                "ref": item_ref(str(r["source"]), r["external_id"], r.get("number")),
                "children": sum(1 for c in kids.get(item_id, []) if kept(c)),
                "done_below": done,
                "total_below": total,
                "waits_on": brief(waits),
                "holds_up": brief(holds),
                "waits_on_count": len(waits),
                "holds_up_count": len(holds),
                "match_below": bool(words) and match_below(item_id),
            }
        )
    loose_total = None
    if parent_id is None and not loose:
        loose_total = sum(1 for i in kids.get(None, []) if kept(i) and not kids.get(i))
    more = start + len(page) < len(level)
    return {
        "parent_id": parent_id,
        "loose": loose if parent_id is None else False,
        "total": len(level),
        "limit": limit,
        "next_cursor": item_cursor(*order(page[-1]), fingerprint) if more and page else None,
        "loose_total": loose_total,
        "items": nodes,
    }
