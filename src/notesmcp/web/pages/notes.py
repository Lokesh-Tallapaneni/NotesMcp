"""Notes and item pages: Notes, a single item, Tags, Search."""

from __future__ import annotations

from veloce import APIRouter, Request, Response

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
    # The shell reads nothing: whether the item exists is answered by the keyed API it calls.
    return render_page(request, "itempage.html", "Item", "tasks", item_id=item_id)


__all__ = ["router"]
