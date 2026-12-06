"""Tag CRUD and listing operations."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import require_scope
from notesmcp.services.insights import tag_counts
from notesmcp.services.pagination import clip_offset, paged_window
from notesmcp.web.deps import WriteService, get_aggregator, get_service
from notesmcp.web.schemas import (
    TagCountResponse,
    TagManageResponse,
    TagsListResponse,
)

router = APIRouter(prefix="/tags", tags=["tags"])


_LIST_TAGS_PAGE_SIZE = 200


@router.get(
    "",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Tags with item counts, most used first, 200 per page (pass next_offset while "
        "truncated=true). Use an id in find_items(tag_ids=...) or a name in tags=..."
    ),
)
async def list_tags(
    svc: Annotated[WriteService, Depends(get_service)],
    offset: int = 0,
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
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Change tags: create (an unused tag), rename (to a new_name that does not exist), "
        "merge (fold name into the existing new_name) or delete (removes the tag from every "
        "item). Tags on synced provider items are refused: change those at the source."
    ),
)
async def manage_tag(
    agg: Annotated[AggregatorService, Depends(get_aggregator)],
    action: Annotated[Literal["create", "rename", "merge", "delete"], Body(embed=True)],
    name: Annotated[str, Body(embed=True)],
    new_name: Annotated[str | None, Body(None, embed=True)] = None,
) -> TagManageResponse:
    """Tag create / rename / merge / delete (multi-source deployments)."""
    if action == "create":
        require_scope("write")
        tag, created = await agg.create_tag(name)
        return TagManageResponse(action=action, name=tag.name, changed=created)
    out = await agg.manage_tag(action, name, new_name)
    return TagManageResponse(**out)


__all__ = ["router"]
