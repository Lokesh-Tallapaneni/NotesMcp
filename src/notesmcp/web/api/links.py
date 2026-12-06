"""Cross-source item linking operations."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import DEFAULT_LINK_TYPE, LinkType
from notesmcp.security.scope import require_scope
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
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
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Add or remove a typed link between two items (for example a design note and the PR "
        "that implements it). link_type: related_to, implements, references (default on add) "
        "or duplicates. Adding twice is idempotent; remove needs link_type and returns "
        "removed=false when no such link existed."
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


@items_router.get(
    "/{item_id}/links",
    expose_as_mcp_tool=True,
    mcp_description=(
        "An item's links, outgoing first, then incoming (each row has `direction`); pass "
        "next_cursor back as cursor until it is null."
    ),
)
async def list_links(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    limit: int = 100,
    cursor: str | None = None,
) -> LinksListResponse:
    """Links touching ``item_id``, outgoing then incoming, a page at a time."""
    size = clip_limit(limit)
    payload = await svc.list_links(item_id)
    rows = [{**row, "direction": "outgoing"} for row in payload.get("outgoing", [])] + [
        {**row, "direction": "incoming"} for row in payload.get("incoming", [])
    ]
    page = paged_window(rows, cursor, size, query_fingerprint("links", item_id))
    return LinksListResponse(
        items=[LinkedItemResponse(**row) for row in page.window],
        next_cursor=page.next_cursor,
        limit=page.limit,
        total=page.total,
    )


__all__ = ["router"]
