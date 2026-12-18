"""Typed links: an item, or a record, to an item. One route creates either, one removes either."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.models import DEFAULT_LINK_TYPE, LinkType, LinkTypeName
from notesmcp.services import records
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import Agg, needs_scope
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


def _one_source(from_item_id: str | None, from_record_id: str | None) -> None:
    if (from_item_id is None) == (from_record_id is None):
        raise ValidationError(
            field="from_item_id", reason="send exactly one of from_item_id and from_record_id"
        )


@router.post(
    "",
    expose_as_mcp_tool=True,
    summary="Create link",
    mcp_description=(
        "Link an item (from_item_id) or a record (from_record_id), exactly one, to an item: "
        "for example a design note and the PR that implements it. link_type defaults to "
        "related_to. Linking twice is idempotent. To point one record at another, set its "
        "reference field with write_record (full toolset only)."
    ),
    dependencies=[needs_scope("write")],
)
async def create_link(
    svc: Agg,
    to_item_id: Annotated[str, Body(embed=True)],
    from_item_id: Annotated[str | None, Body(None, embed=True)] = None,
    from_record_id: Annotated[str | None, Body(None, embed=True)] = None,
    link_type: Annotated[LinkTypeName | None, Body(None, embed=True)] = None,
) -> LinkResponse:
    """Add one typed link; 201 with the link."""
    _one_source(from_item_id, from_record_id)
    kind = _parse_link_type(link_type)
    if from_record_id is not None:
        await records.link_record(svc, from_record_id, to_item_id, kind.value)
    else:
        assert from_item_id is not None  # one of the two, checked above
        await svc.link_items(from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind)
    answer_created()
    return LinkResponse(
        from_item_id=from_item_id,
        from_record_id=from_record_id,
        to_item_id=to_item_id,
        link_type=kind.value,
    )


@router.delete(
    "",
    expose_as_mcp_tool=True,
    summary="Delete link",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Remove one typed link from an item (from_item_id) or a record (from_record_id), "
        "exactly one, to an item (404 when there is no such link)."
    ),
    status_code=204,
    dependencies=[needs_scope("write")],
)
async def delete_link(
    svc: Agg,
    to_item_id: str,
    link_type: LinkTypeName,
    from_item_id: str | None = None,
    from_record_id: str | None = None,
) -> None:
    """Remove one typed link."""
    _one_source(from_item_id, from_record_id)
    kind = _parse_link_type(link_type)
    source = from_record_id or from_item_id
    if from_record_id is not None:
        removed = await records.link_record(
            svc, from_record_id, to_item_id, kind.value, remove=True
        )
    else:
        assert from_item_id is not None  # one of the two, checked above
        removed = await svc.unlink_items(
            from_item_id=from_item_id, to_item_id=to_item_id, link_type=kind
        )
    if not removed:
        raise NotFoundError(f"no {kind.value} link from {source} to {to_item_id}")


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
    svc: Agg,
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
