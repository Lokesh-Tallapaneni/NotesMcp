"""Projects HTML catalog page — flat sortable table + inline management.

Server-render fetches every project (optionally archived) plus item
counts in one pass (single find_items scan, grouped in Python) so the
per-row `items_total` / `open_tasks` columns don't cost one API call
each. Client-side JS runs the mutations (create / rename / archive) via
the existing /api/create-project · /rename-project · /archive-project
endpoints.
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends, Request, Response

from notesmcp.web.aggregates import project_counts
from notesmcp.web.deps import WriteService, get_service

router = APIRouter(tags=["projects"])


@router.get("/projects")
async def projects_page(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
    include_archived: bool = False,
) -> Response:
    """Project catalog with per-row counts + drawer for rename/archive."""
    projects = await svc.list_projects(include_archived=include_archived)
    by_proj_total, by_proj_open = await project_counts(svc, include_archived=include_archived)
    proj_name_by_id = {str(p.id): p.name for p in projects}
    rows = [
        {
            "id": str(p.id),
            "name": p.name,
            "parent_id": str(p.parent_id) if p.parent_id else "",
            "parent_name": proj_name_by_id.get(str(p.parent_id), "") if p.parent_id else "",
            "archived": p.archived,
            "items_total": by_proj_total.get(str(p.id), 0),
            "open_tasks": by_proj_open.get(str(p.id), 0),
            "created_at": p.created_at.isoformat(),
            "updated_at": p.updated_at.isoformat(),
            "updated_short": p.updated_at.strftime("%Y-%m-%d"),
        }
        for p in projects
    ]
    active_count = sum(1 for p in projects if not p.archived)
    archived_count = len(projects) - active_count
    root_count = sum(1 for p in projects if p.parent_id is None)
    avg_items = (
        round(
            sum(by_proj_total.get(str(p.id), 0) for p in projects if not p.archived) / active_count,
            1,
        )
        if active_count
        else 0
    )
    parent_options = [{"id": str(p.id), "name": p.name} for p in projects if not p.archived]
    resp: Response = request.app.state.templates.TemplateResponse(
        "projects.html",
        {
            "view_title": "Projects",
            "rows": rows,
            "row_count": len(rows),
            "kpis": {
                "total": len(projects),
                "active": active_count,
                "archived": archived_count,
                "roots": root_count,
                "avg_items": avg_items,
            },
            "include_archived": include_archived,
            "parent_options": parent_options,
        },
    )
    return resp


__all__ = ["router"]
