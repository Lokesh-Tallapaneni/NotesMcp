"""Cross-source item linking operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.models import DEFAULT_LINK_TYPE, LinkType
from notesmcp.security.scope import require_scope
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import (
    LinkedItemResponse,
    LinkResponse,
    LinksListResponse,
)

router = APIRouter(prefix="/links", tags=["links"])
items_router = APIRouter(prefix="/items", tags=["links"])
routers = (router, items_router)


def _parse_link_type(raw: str | None) -> LinkType:
    """Coerce wire-format string into a LinkType; raise ValidationError on miss."""
    if raw is None:
        return DEFAULT_LINK_TYPE
    try:
        return LinkType(raw)
    except ValueError as e:
        raise ValidationError(field="link_type", reason=f"unknown link_type: {raw!r}") from e


@router.post(
    "",
    expose_as_mcp_tool=True,
    summary="Create link",
    mcp_description=(
        "Link two items (for example a design note and the PR that implements it). link_type: "
        "related_to (the default), implements, references or duplicates. Linking twice is "
        "idempotent."
    ),
)
async def create_link(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    from_item_id: Annotated[str, Body(embed=True)],
    to_item_id: Annotated[str, Body(embed=True)],
    link_type: Annotated[str | None, Body(None, embed=True)] = None,
) -> LinkResponse:
    """Add one typed link; 201 with the link."""
    require_scope("write")  # before validation, so a read key learns nothing about the input
    kind = _parse_link_type(link_type)
    await svc.link_items(from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind)
    answer_created()
    return LinkResponse(from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind.value)


@router.delete(
    "/{from_item_id}/{to_item_id}/{link_type}",
    expose_as_mcp_tool=True,
    summary="Delete link",
    mcp_annotations={"destructiveHint": True},
    mcp_description="Remove one typed link between two items (404 when there is no such link).",
    status_code=204,
)
async def delete_link(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    from_item_id: str,
    to_item_id: str,
    link_type: str,
) -> None:
    """Remove one typed link."""
    require_scope("write")
    kind = _parse_link_type(link_type)
    if not await svc.unlink_items(from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind):
        raise NotFoundError(f"no {kind.value} link from {from_item_id} to {to_item_id}")


@items_router.get(
    "/{item_id}/links",
    expose_as_mcp_tool=True,
    summary="List links",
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
