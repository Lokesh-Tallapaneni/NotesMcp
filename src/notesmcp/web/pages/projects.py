"""Project and structure pages: Projects, a project, Tree, Map, Insights."""

from __future__ import annotations

from veloce import APIRouter, Request, Response

from notesmcp.web.pages._render import render_page

router = APIRouter(tags=["pages"])


@router.get("/projects")
async def projects_page(request: Request) -> Response:
    # The + button makes a project here (a sheet with name and parent), not an item.
    return render_page(request, "adminpage.html", "Projects", "projects", fab_new="project")


@router.get("/projects/{project_id}")
async def project_page(request: Request, project_id: str) -> Response:
    return render_page(request, "projectpage.html", "Project", "projects", project_id=project_id)


@router.get("/tree")
async def tree_page(request: Request) -> Response:
    return render_page(request, "graphpage.html", "Tree", "tree")


@router.get("/map")
async def map_page(request: Request) -> Response:
    return render_page(request, "graphpage.html", "Map", "map")


@router.get("/insights")
async def insights_page(request: Request) -> Response:
    return render_page(request, "insights.html", "Insights", "insights")


__all__ = ["router"]
