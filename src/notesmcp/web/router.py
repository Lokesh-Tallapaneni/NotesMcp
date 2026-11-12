"""The composite router ``create_app`` mounts: pages, the JSON API and inbound webhooks."""

from __future__ import annotations

from veloce import APIRouter, RedirectResponse

from notesmcp.web import api, pages
from notesmcp.web.api import webhooks

router = APIRouter()


@router.get("/")
async def root() -> RedirectResponse:
    """Landing page — 307 to /today (the daily-triage console)."""
    return RedirectResponse("/today", status_code=307)


router.include_router(pages.router)
router.include_router(api.router)
router.include_router(webhooks.router)

__all__ = ["router"]
