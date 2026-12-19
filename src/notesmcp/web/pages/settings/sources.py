"""Settings and Connect page shells; credentials are saved through ``/api/v1/settings/sources``."""

from __future__ import annotations

from typing import Any

from veloce import APIRouter, Request

router = APIRouter(tags=["settings", "sources"])


@router.get("/settings")
async def settings_index(request: Request) -> Any:
    """Settings shell; every section loads from ``/api/v1/settings/*``."""
    from notesmcp.web.pages._render import render_page as _page

    return _page(request, "settingspage.html", "Settings", "settings")


@router.get("/settings/next-steps")
async def settings_setup_steps(request: Request) -> Any:
    """The steps after the first password: who can reach NotesMCP, sign-in start, AI tools."""
    from notesmcp.web.pages._render import render_page as _page

    return _page(request, "setupsteps.html", "Finish setting up", "settings")


@router.get("/settings/connect")
async def settings_connect(request: Request) -> Any:
    """Connect-a-source wizard shell; it uses ``/api/v1/settings/sources``."""
    from notesmcp.web.pages._render import render_page as _page

    return _page(request, "connectpage.html", "Connect a source", "sources", kind="connect")


__all__ = ["router"]
