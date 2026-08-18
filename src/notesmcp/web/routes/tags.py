"""Tag CRUD and listing operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.ids import as_item_id
from notesmcp.core.models import ItemQuery
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_item
from notesmcp.web.schemas import ItemResponse, TagCountResponse, TagsListResponse

WriteService = AggregatorService | ItemService

router = APIRouter(tags=["tags"])


_LIST_TAGS_PAGE_SIZE = 200


@router.post(
    "/api/list-tags",
    expose_as_mcp_tool=True,
    mcp_description=(
        "List tags with their item counts. Returns "
        "{tags: [{name, item_count}, ...], truncated, total, next_offset} "
        "sorted by count desc. `total` is the pre-slice tag count; "
        "`next_offset` is the offset to pass on the next call when truncated "
        "(null when there are no more pages). Page size 200. Example: pick the "
        "top 3 tags to feature on a dashboard → call list_tags with default "
        "offset, take the first three entries in the response."
    ),
)
async def list_tags(
    request: Request,
    offset: Annotated[int, Body(0, embed=True)] = 0,
) -> TagsListResponse:
    """List tags with item counts, paginated in windows of 200."""
    svc: WriteService = request.app.state.service
    tags = await svc.list_tags()
    offset = max(0, offset)
    window = tags[offset : offset + _LIST_TAGS_PAGE_SIZE]
    truncated = len(tags) > offset + _LIST_TAGS_PAGE_SIZE
    all_items = await svc.find_items(
        ItemQuery(limit=10_000, include_archived=True, include_snoozed=True)
    )
    counts: dict[str, int] = {t.id: 0 for t in window}
    for item in all_items:
        for tag_id in item.tag_ids:
            if tag_id in counts:
                counts[tag_id] += 1
    out = [TagCountResponse(name=t.name, item_count=counts[t.id]) for t in window]
    out.sort(key=lambda x: x.item_count, reverse=True)
    return TagsListResponse(
        tags=out,
        truncated=truncated,
        total=len(tags),
        next_offset=(offset + len(window)) if truncated else None,
    )


# HTTP-only (folded into update_item on the MCP surface).
@router.post("/api/add-tags")
async def add_tags(
    request: Request,
    item_id: Annotated[str, Body(embed=True)],
    tags: Annotated[list[str], Body(embed=True)],
) -> ItemResponse:
    """Add tags to ``item_id``."""
    svc: WriteService = request.app.state.service
    return serialize_item(await svc.add_tags(as_item_id(item_id), list(tags)))


# HTTP-only (folded into update_item on the MCP surface).
@router.post("/api/remove-tags")
async def remove_tags(
    request: Request,
    item_id: Annotated[str, Body(embed=True)],
    tags: Annotated[list[str], Body(embed=True)],
) -> ItemResponse:
    """Remove tags from ``item_id``."""
    svc: WriteService = request.app.state.service
    return serialize_item(await svc.remove_tags(as_item_id(item_id), list(tags)))


__all__ = ["router"]
