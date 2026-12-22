"""Typed links: an item, or a record, to an item. One route creates either, one removes either."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.models import BLOCKS, DEFAULT_LINK_TYPE, EdgeTypeName, LinkType
from notesmcp.services import records
from notesmcp.services.item_updates import expected_kwargs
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


def _one_source(from_item_id: str | None, from_record_id: str | None) -> None:
    if (from_item_id is None) == (from_record_id is None):
        raise ValidationError(
            field="from_item_id", reason="send exactly one of from_item_id and from_record_id"
        )


def _blocker(from_item_id: str | None, link_type: str | None, expected: str | None) -> str | None:
    """The blocking item of a ``blocks`` link, None for any other link type.

    A dependency is between items only, and ``expected_updated_at`` (the blocked item's, as
    read) belongs to it alone.
    """
    if link_type != BLOCKS:
        if expected is not None:
            raise ValidationError(
                field="expected_updated_at", reason="only a blocks link takes expected_updated_at"
            )
        return None
    if from_item_id is None:
        raise ValidationError(field="from_record_id", reason="a blocks link starts at an item")
    return from_item_id


@router.post(
    "",
    expose_as_mcp_tool=True,
    summary="Create link",
    mcp_description=(
        "Link an item (from_item_id) or a record (from_record_id), exactly one, to an item: "
        "for example a design note and the PR that implements it. link_type defaults to "
        "related_to. Linking twice is idempotent. To point one record at another, set its "
        "reference field with write_record (full toolset only).\n"
        "link_type=blocks is a dependency between items: from must be done before to, so to "
        "waits and cannot be completed first. Cycles and self-dependencies are refused; "
        "expected_updated_at (to's updated_at as read) makes it a 409 if to changed since."
    ),
    dependencies=[needs_scope("write")],
)
async def create_link(
    svc: Agg,
    to_item_id: Annotated[str, Body(embed=True)],
    from_item_id: Annotated[str | None, Body(None, embed=True)] = None,
    from_record_id: Annotated[str | None, Body(None, embed=True)] = None,
    link_type: Annotated[EdgeTypeName | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> LinkResponse:
    """Add one typed link, or a dependency for ``blocks``; 201 with it."""
    _one_source(from_item_id, from_record_id)
    blocker = _blocker(from_item_id, link_type, expected_updated_at)
    if blocker is not None:
        expected = expected_kwargs(expected_updated_at)
        await svc.add_dependency(as_item_id(blocker), as_item_id(to_item_id), **expected)
        answer_created()
        return LinkResponse(
            from_item_id=blocker, from_record_id=None, to_item_id=to_item_id, link_type=BLOCKS
        )
    kind = LinkType(link_type) if link_type is not None else DEFAULT_LINK_TYPE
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
        "exactly one, to an item (404 when there is no such link). link_type=blocks removes "
        "a dependency; expected_updated_at (to's) makes it a 409 if to changed since."
    ),
    status_code=204,
    dependencies=[needs_scope("write")],
)
async def delete_link(
    svc: Agg,
    to_item_id: str,
    link_type: EdgeTypeName,
    from_item_id: str | None = None,
    from_record_id: str | None = None,
    expected_updated_at: str | None = None,
) -> None:
    """Remove one typed link, or a dependency for ``blocks``."""
    _one_source(from_item_id, from_record_id)
    blocker = _blocker(from_item_id, link_type, expected_updated_at)
    if blocker is not None:
        expected = expected_kwargs(expected_updated_at)
        if not await svc.remove_dependency(as_item_id(blocker), as_item_id(to_item_id), **expected):
            raise NotFoundError(f"no dependency of {to_item_id} on {blocker}")
        return
    kind = LinkType(link_type)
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
    return LinksListResponse.paged(page, items=[LinkedItemResponse(**row) for row in page.window])


__all__ = ["router"]
