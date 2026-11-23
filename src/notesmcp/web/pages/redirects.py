"""Legacy URLs that now land on the current pages."""

from __future__ import annotations

from urllib.parse import quote, urlencode

from veloce import APIRouter, RedirectResponse

router = APIRouter(tags=["pages"])


@router.get("/console")
async def console(q: str = "") -> RedirectResponse:
    """Legacy console URL: a query goes to Search, anything else to Today."""
    return RedirectResponse("/search?" + urlencode({"q": q}) if q else "/today", status_code=307)


@router.get("/dashboard")
async def dashboard() -> RedirectResponse:
    """Legacy dashboard URL: its counts and charts live on Insights."""
    return RedirectResponse("/insights", status_code=307)


@router.get("/project/{project_id}")
async def project(project_id: str) -> RedirectResponse:
    """Legacy project URL: the project's own page."""
    return RedirectResponse("/projects/" + quote(project_id, safe=""), status_code=307)


@router.get("/tag/{name}")
async def tag(name: str) -> RedirectResponse:
    return RedirectResponse("/search?" + urlencode({"q": "#" + name}), status_code=307)


@router.get("/source/{name}")
async def source_page(name: str) -> RedirectResponse:
    return RedirectResponse("/search?" + urlencode({"q": "source:" + name}), status_code=307)


__all__ = ["router"]
