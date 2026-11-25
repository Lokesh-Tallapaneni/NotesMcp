"""Notes and item pages: Notes, a single item, Tags, Search."""

from __future__ import annotations

from veloce import APIRouter, Request, Response

from notesmcp.security.middleware import may_read_items
from notesmcp.services.items import item_exists
from notesmcp.web import state as app_state
from notesmcp.web.pages._render import render_page

router = APIRouter(tags=["pages"])


@router.get("/notes")
async def notes_page(request: Request) -> Response:
    return render_page(request, "notespage.html", "Notes", "notes")


@router.get("/tags")
async def tags_page(request: Request) -> Response:
    return render_page(request, "adminpage.html", "Tags", "tags")


@router.get("/search")
async def search_page(request: Request, q: str = "") -> Response:
    return render_page(request, "miscpage.html", "Search", "search", q=q)


@router.get("/item/{item_id}")
async def item_page(request: Request, item_id: str) -> Response:
    """The item shell; a missing item gets a readable 404 page, but only for a caller who could
    read items anyway, so a signed-out visitor learns nothing about which ids exist."""
    if may_read_items(request) and not await item_exists(app_state.service(request.app), item_id):
        resp = render_page(request, "itemgone.html", "Item not found", "tasks", fab=False)
        resp.status_code = 404
        return resp
    return render_page(request, "itempage.html", "Item", "tasks", item_id=item_id, fab=False)


__all__ = ["router"]
