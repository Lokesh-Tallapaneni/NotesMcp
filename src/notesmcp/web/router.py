"""The composite router ``create_app`` mounts: the pages and the JSON API (and webhooks)."""

from __future__ import annotations

from veloce import APIRouter, RedirectResponse

from notesmcp.web import api, pages

router = APIRouter()


@router.get("/")
async def root() -> RedirectResponse:
    """Landing page — 307 to /today (the daily-triage console)."""
    return RedirectResponse("/today", status_code=307)


router.include_router(pages.router)
router.include_router(api.router)

__all__ = ["router"]
