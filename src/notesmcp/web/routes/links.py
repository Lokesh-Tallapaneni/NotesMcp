"""Cross-source item linking operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import DEFAULT_LINK_TYPE, LinkType
from notesmcp.web.guards import require_aggregator
from notesmcp.web.schemas import (
    LinkedItemResponse,
    LinkOkResponse,
    LinksListResponse,
    UnlinkResponse,
)

router = APIRouter(tags=["links"])


def _parse_link_type(raw: str | None) -> LinkType:
    """Coerce wire-format string into a LinkType; raise ValidationError on miss."""
    if raw is None or raw == "":
        return DEFAULT_LINK_TYPE
    try:
        return LinkType(raw)
    except ValueError as e:
        raise ValidationError(field="link_type", reason=f"unknown link_type: {raw!r}") from e


@router.post(
    "/api/links",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Link two items together so they show up as related on each other's pages. "
        "Use when a Notion design, a GitHub PR, and a Todoist task are about the same "
        "piece of work. link_type is one of related_to, implements, references, "
        "duplicates. Self-links are rejected; duplicate triples are idempotent."
    ),
)
async def link_items(
    request: Request,
    from_item_id: Annotated[str, Body(embed=True)],
    to_item_id: Annotated[str, Body(embed=True)],
    link_type: Annotated[str | None, Body(DEFAULT_LINK_TYPE.value, embed=True)] = (
        DEFAULT_LINK_TYPE.value
    ),
) -> LinkOkResponse:
    """Record a typed link between two items across sources."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="link_items")
    kind = _parse_link_type(link_type)
    await svc.link_items(
        from_item_id=from_item_id,
        to_item_id=to_item_id,
        link_type=kind,
    )
    return LinkOkResponse(
        ok=True,
        from_item_id=from_item_id,
        to_item_id=to_item_id,
        link_type=kind.value,
    )


@router.post(
    "/api/links/remove",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Remove a previously-recorded link between two items. Returns "
        "{ok, removed} — removed=false means no matching link existed."
    ),
)
async def unlink_items(
    request: Request,
    from_item_id: Annotated[str, Body(embed=True)],
    to_item_id: Annotated[str, Body(embed=True)],
    link_type: Annotated[str, Body(embed=True)],
) -> UnlinkResponse:
    """Remove a typed link between two items."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="unlink_items")
    kind = _parse_link_type(link_type)
    removed = await svc.unlink_items(
        from_item_id=from_item_id,
        to_item_id=to_item_id,
        link_type=kind,
    )
    return UnlinkResponse(ok=True, removed=removed)


_LINKS_PAGE_SIZE = 500


@router.get(
    "/api/items/{item_id}/links",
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
    request: Request,
    item_id: str,
    offset_outgoing: int = 0,
    offset_incoming: int = 0,
) -> LinksListResponse:
    """Return outgoing and incoming links touching ``item_id``, paginated per direction."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="list_links")
    payload = await svc.list_links(item_id)
    outgoing = payload.get("outgoing", [])
    incoming = payload.get("incoming", [])
    off_out = max(0, offset_outgoing)
    off_in = max(0, offset_incoming)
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
