"""System pages: Activity, Agents, Sources, Archive."""

from __future__ import annotations

from veloce import APIRouter, Request, Response

from notesmcp.web.pages._render import render_page

router = APIRouter(tags=["pages"])


@router.get("/activity")
async def activity_page(request: Request) -> Response:
    return render_page(request, "adminpage.html", "Activity", "activity")


@router.get("/agents")
async def agents_page(request: Request) -> Response:
    return render_page(request, "agentspage.html", "Agents", "agents")


@router.get("/sources")
async def sources_page(request: Request) -> Response:
    return render_page(request, "adminpage.html", "Sources", "sources")


@router.get("/archive")
async def archive_page(request: Request) -> Response:
    return render_page(request, "archivepage.html", "Archive", "archive")


__all__ = ["router"]
