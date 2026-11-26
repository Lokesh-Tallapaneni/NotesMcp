"""Graph read model for the Tree and Map pages."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.relationships import open_blockers
from notesmcp.services._shared import (
    days_overdue,
    task_status,
)


async def graph_view(agg: AggregatorService) -> dict[str, Any]:
    """Every live item with its parent and status, plus dependency edges (Tree and Map pages)."""
    now = agg.local_day.now()
    rows, edges, graph = await agg.relationship_snapshot()
    nodes = []
    for r in rows:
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
                "ref": r["external_id"],
                "parent_id": r["parent_item_id"],
                "waiting_on": waiting,
                "is_task": bool(r["is_task"]),
                "project_id": r["project_id"],
            }
        )
    return {"nodes": nodes, "blocks": [list(e) for e in edges]}


# Above this many map items, clients show one card per project instead of a single board.
MAP_CLUSTER_THRESHOLD = 120
NO_PROJECT = "none"


async def map_view(agg: AggregatorService, *, project_id: str | None = None) -> dict[str, Any]:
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


async def map_clusters(agg: AggregatorService) -> dict[str, Any]:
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
            "path": _project_path(pid, projects) if pid in projects else "No project",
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
            }
        )
    present = {n["id"] for n in nodes}
    return nodes, [list(e) for e in edges if e[0] in present and e[1] in present]


def _project_path(pid: str, projects: dict[str, Any]) -> str:
    """ "Eng / Payments": the project's name after its ancestors' (cycles stop the walk)."""
    names: list[str] = []
    seen: set[str] = set()
    at: str | None = pid
    while at and at in projects and at not in seen:
        seen.add(at)
        names.append(str(projects[at]["name"]))
        at = str(projects[at]["parent_id"]) if projects[at]["parent_id"] else None
    return " / ".join(reversed(names))
