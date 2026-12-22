"""The composite router ``create_app`` mounts: the pages and the JSON API (and webhooks)."""

from __future__ import annotations

from veloce import APIRouter, RedirectResponse, Request

from notesmcp.web import api, pages
from notesmcp.web import state as app_state

router = APIRouter()


@router.get("/")
async def root(request: Request) -> RedirectResponse:
    """Today, or setup while no password is chosen and this browser has not put it off."""
    store = app_state.settings_store(request)
    if (
        store is not None
        and not request.cookies.get(app_state.SETUP_LATER_COOKIE)
        and await store.password_hash() is None
    ):
        return RedirectResponse("/setup", status_code=307)
    return RedirectResponse("/today", status_code=307)


router.include_router(pages.router)
router.include_router(api.router)

__all__ = ["router"]
