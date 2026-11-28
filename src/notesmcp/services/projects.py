"""Project page read model."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.services._shared import (
    TASK_ROW_CAP,
    parse_time,
    require_project,
    tag_names,
    task_row,
)


async def project_view(agg: AggregatorService, project_id: str) -> dict[str, Any]:
    """One project's counts, the tasks holding it up, what is due next and its notes."""
    project = await require_project(agg, project_id)
    now = agg.local_day.now()
    rows = await agg.cache.find_item_rows(
        project_id=project_id,
        include_snoozed=True,
        limit=TASK_ROW_CAP,
        projection="summary",
        order_by="due",
        order="asc",
    )
    graph = await agg.relationship_graph()
    names = {project_id: str(project["name"])}
    tags = await tag_names(agg, [str(r["id"]) for r in rows])
    priorities = await agg.cache.get_priorities([str(r["id"]) for r in rows])
    tasks = [
        task_row(r, graph=graph, projects=names, tags=tags, now=now, priorities=priorities)
        for r in rows
        if r["is_task"]
    ]
    open_tasks = [t for t in tasks if not t["done"]]
    dated = sorted((t for t in open_tasks if t["due_at"]), key=lambda t: str(t["due_at"]))
    counts = {
        "done": sum(1 for t in tasks if t["done"]),
        "total": len(tasks),
        "overdue": sum(1 for t in open_tasks if t["status"] == "overdue"),
        "waiting": sum(1 for t in open_tasks if t["status"] == "waiting"),
    }
    updates = await agg.cache.list_project_updates(project_id, limit=20)
    target_at = await agg.cache.get_project_target(project_id)
    target = parse_time(target_at)
    reported = next((u["health"] for u in updates if u["health"]), None)
    computed = "off_track" if counts["overdue"] else "at_risk" if counts["waiting"] else "on_track"
    return {
        "project": {
            "id": project_id,
            "name": project["name"],
            "archived": bool(project["archived"]),
        },
        "counts": counts,
        "target_at": target_at,
        "days_to_target": (
            (target.astimezone(now.tzinfo).date() - now.date()).days if target is not None else None
        ),
        "health": reported or computed,
        "health_reported": reported is not None,
        "updates": updates,
        "burnup": _burnup(rows, now),
        "blocking": sorted(
            (t for t in open_tasks if t["holds_up"]), key=lambda t: -int(t["holds_up"])
        )[:5],
        "next_due": dated[:5],
        "tasks": open_tasks,
        "notes": [
            {"id": str(r["id"]), "title": r["title"], "updated_at": r["updated_at"]}
            for r in rows
            if not r["is_task"] and not r["archived"]
        ],
    }


def _burnup(rows: list[dict[str, Any]], now: datetime, weeks: int = 4) -> list[dict[str, Any]]:
    """Scope (tasks created by then) and done (tasks finished by then) at the end of each week.

    ``now`` is ``LocalDay.now()``, so each point's date is a local date.
    """
    tasks = [r for r in rows if r["is_task"]]
    points = []
    for back in range(weeks - 1, -1, -1):
        end = now - timedelta(days=7 * back)
        scope = sum(1 for r in tasks if (parse_time(r["created_at"]) or now) <= end)
        done = sum(1 for r in tasks if r["done"] and (parse_time(r["done_at"]) or now) <= end)
        points.append({"at": end.date().isoformat(), "scope": scope, "done": done})
    return points
