"""Cross-source item linking operations."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import DEFAULT_LINK_TYPE, LinkType
from notesmcp.security.scope import require_scope
from notesmcp.services.pagination import clip_offset
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import (
    LinkedItemResponse,
    LinkOkResponse,
    LinksListResponse,
    UnlinkResponse,
)

router = APIRouter(prefix="/links", tags=["links"])
items_router = APIRouter(prefix="/items", tags=["links"])
routers = (router, items_router)


def _parse_link_type(raw: str | None) -> LinkType:
    """Coerce wire-format string into a LinkType; raise ValidationError on miss."""
    if raw is None or raw == "":
        return DEFAULT_LINK_TYPE
    try:
        return LinkType(raw)
    except ValueError as e:
        raise ValidationError(field="link_type", reason=f"unknown link_type: {raw!r}") from e


@router.post(
    "/manage",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Add or remove a typed link between two items.\n"
        "- action=add: link them so they show up as related on each other's pages (a Notion "
        "design, a GitHub PR and a Todoist task about the same work). link_type is one of "
        "related_to, implements, references, duplicates (default references). Self-links are "
        "rejected; a repeated link is idempotent. Returns {ok, from_item_id, to_item_id, "
        "link_type}\n"
        "- action=remove: needs link_type; returns {ok, removed}, where removed=false means no "
        "matching link existed\n"
        "Example: {action: 'add', from_item_id: 'A', to_item_id: 'B', link_type: 'implements'}."
    ),
)
async def manage_link(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    action: Annotated[Literal["add", "remove"], Body(embed=True)],
    from_item_id: Annotated[str, Body(embed=True)],
    to_item_id: Annotated[str, Body(embed=True)],
    link_type: Annotated[str | None, Body(None, embed=True)] = None,
) -> LinkOkResponse | UnlinkResponse:
    """Consolidated link tool: add or remove one typed link."""
    require_scope("write")  # before validation, so a read key learns nothing about the input
    if action == "remove" and not link_type:
        raise ValidationError(field="link_type", reason="required for action=remove")
    kind = _parse_link_type(link_type)
    if action == "add":
        await svc.link_items(from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind)
        return LinkOkResponse(
            ok=True, from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind.value
        )
    removed = await svc.unlink_items(
        from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind
    )
    return UnlinkResponse(ok=True, removed=removed)


_LINKS_PAGE_SIZE = 500


@items_router.get(
    "/{item_id}/links",
    expose_as_mcp_tool=True,
    mcp_description=(
        "List all links touching this item. Returns "
        "{outgoing, incoming, truncated, totals, next_offsets} where each entry "
        "carries {item_id, link_type, created_at, item_title, item_source}. Both "
        "direction lists page in windows of 500 — pass offset_outgoing / "
        "offset_incoming to fetch subsequent pages. `totals` is the pre-slice "
        "size of each direction; `next_offsets` gives the offset to use on the "
        "next call per direction (null when that direction has no more pages)."
    ),
)
async def list_links(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    offset_outgoing: int = 0,
    offset_incoming: int = 0,
) -> LinksListResponse:
    """Return outgoing and incoming links touching ``item_id``, paginated per direction."""
    payload = await svc.list_links(item_id)
    outgoing = payload.get("outgoing", [])
    incoming = payload.get("incoming", [])
    off_out = clip_offset(offset_outgoing)
    off_in = clip_offset(offset_incoming)
    window_out = outgoing[off_out : off_out + _LINKS_PAGE_SIZE]
    window_in = incoming[off_in : off_in + _LINKS_PAGE_SIZE]
    trunc_out = len(outgoing) > off_out + _LINKS_PAGE_SIZE
    trunc_in = len(incoming) > off_in + _LINKS_PAGE_SIZE
    next_offsets: dict[str, int] = {}
    if trunc_out:
        next_offsets["outgoing"] = off_out + len(window_out)
    if trunc_in:
        next_offsets["incoming"] = off_in + len(window_in)
    return LinksListResponse(
        outgoing=[LinkedItemResponse(**row) for row in window_out],
        incoming=[LinkedItemResponse(**row) for row in window_in],
        truncated={"outgoing": trunc_out, "incoming": trunc_in},
        totals={"outgoing": len(outgoing), "incoming": len(incoming)},
        next_offsets=next_offsets or None,
    )


__all__ = ["router"]
