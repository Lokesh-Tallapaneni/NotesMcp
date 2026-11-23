"""Tag CRUD and listing operations."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.ids import as_item_id
from notesmcp.operations.serialization import serialize_item
from notesmcp.services.insights import tag_counts
from notesmcp.services.pagination import clip_offset, paged_window
from notesmcp.web.deps import WriteService, get_aggregator, get_service, needs_scope
from notesmcp.web.schemas import (
    ItemResponse,
    TagCountResponse,
    TagManageResponse,
    TagsListResponse,
)

router = APIRouter(prefix="/tags", tags=["tags"])


_LIST_TAGS_PAGE_SIZE = 200


@router.post(
    "/list",
    expose_as_mcp_tool=True,
    mcp_description=(
        "List tags with their item counts. Returns "
        "{tags: [{id, name, item_count}, ...], truncated, total, next_offset} "
        "sorted by count desc. `total` is the pre-slice tag count; "
        "`next_offset` is the offset to pass on the next call when truncated "
        "(null when there are no more pages). Page size 200. Example: pick the "
        "top 3 tags to feature on a dashboard → call list_tags with default "
        "offset, take the first three entries in the response. Pass an `id` to "
        "find_items(tag_ids=[...]), or the name to find_items(tags=[...])."
    ),
)
async def list_tags(
    svc: Annotated[WriteService, Depends(get_service)],
    offset: Annotated[int, Body(0, embed=True)] = 0,
) -> TagsListResponse:
    """List tags with item counts, paginated in windows of 200."""
    tags = await svc.list_tags()
    offset = clip_offset(offset)
    counts = await tag_counts(svc, include_archived=True)
    # Rank every tag before paging, so the busiest tags are on the first page.
    ranked = sorted(tags, key=lambda t: counts.get(str(t.id), 0), reverse=True)
    page = paged_window(ranked, offset, _LIST_TAGS_PAGE_SIZE)
    out = [
        TagCountResponse(id=str(t.id), name=t.name, item_count=counts.get(str(t.id), 0))
        for t in page.window
    ]
    return TagsListResponse(
        tags=out,
        truncated=page.truncated,
        total=page.total,
        next_offset=page.next_offset,
    )


@router.post(
    "/manage",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Rename, merge or delete a tag. action=rename needs new_name (must not exist); "
        "action=merge folds `name` into the existing tag new_name and removes `name`; "
        "action=delete removes the tag from every item. Tags used by synced provider items "
        "are refused: change those at the source."
    ),
)
async def manage_tag(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    action: Annotated[Literal["rename", "merge", "delete"], Body(embed=True)],
    name: Annotated[str, Body(embed=True)],
    new_name: Annotated[str | None, Body(None, embed=True)] = None,
) -> TagManageResponse:
    """Tag rename / merge / delete (multi-source deployments)."""
    out = await agg.manage_tag(action, name, new_name)
    return TagManageResponse(**out)


# HTTP-only; tags are otherwise created by adding them to an item.
@router.post("/create", dependencies=[needs_scope("write")])
async def create_tag(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    name: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Create an unused local tag (the name is normalised like any other tag)."""
    tag, created = await agg.create_tag(name)
    return {"name": tag.name, "created": created}


# HTTP-only (folded into update_item on the MCP surface).
@router.post("/add")
async def add_tags(
    item_id: Annotated[str, Body(embed=True)],
    tags: Annotated[list[str], Body(embed=True)],
    svc: Annotated[WriteService, Depends(get_service)],
) -> ItemResponse:
    """Add tags to ``item_id``."""
    return serialize_item(await svc.add_tags(as_item_id(item_id), list(tags)))


# HTTP-only (folded into update_item on the MCP surface).
@router.post("/remove")
async def remove_tags(
    item_id: Annotated[str, Body(embed=True)],
    tags: Annotated[list[str], Body(embed=True)],
    svc: Annotated[WriteService, Depends(get_service)],
) -> ItemResponse:
    """Remove tags from ``item_id``."""
    return serialize_item(await svc.remove_tags(as_item_id(item_id), list(tags)))


__all__ = ["router"]
