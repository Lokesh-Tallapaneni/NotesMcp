"""Graph read model for the Tree and Map pages."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.relationships import open_blockers
from notesmcp.services._shared import (
    days_overdue,
    task_status,
)


async def graph_view(agg: AggregatorService) -> dict[str, Any]:
    """Every live item with its parent and status, plus dependency edges (Tree and Map pages)."""
    now = datetime.now(UTC)
    rows, edges = await agg.cache.load_relationship_rows()
    graph = await agg.relationship_graph()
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
