"""Tag CRUD and listing operations."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body

from notesmcp.aggregator import AggregatorService
from notesmcp.core.models import Tag
from notesmcp.services.insights import tag_counts
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import (
    TagChangedResponse,
    TagCountResponse,
    TagDeletedResponse,
    TagsListResponse,
)

router = APIRouter(prefix="/tags", tags=["tags"])


_LIST_TAGS_PAGE_SIZE = 200


@router.get(
    "",
    expose_as_mcp_tool=True,
    summary="List tags",
    mcp_description=(
        "Tags with item counts, most used first; q: names containing it (limit 1-500; "
        "next_cursor as cursor until it is null). Use an id in find_items(tag_ids=...) or a "
        "name in tags=..."
    ),
)
async def list_tags(
    svc: Agg,
    limit: int = _LIST_TAGS_PAGE_SIZE,
    cursor: str | None = None,
    q: str | None = None,
) -> TagsListResponse:
    """List tags with item counts, most used first; ``q`` keeps names that contain it."""
    size = clip_limit(limit)
    words = (q or "").strip().lower()
    tags = [t for t in await svc.list_tags() if words in t.name.lower()]
    counts = await tag_counts(svc, include_archived=True)
    # Rank every tag before paging, so the busiest tags are on the first page.
    ranked = sorted(tags, key=lambda t: counts.get(str(t.id), 0), reverse=True)
    page = paged_window(ranked, cursor, size, query_fingerprint("tags", words))
    out = [
        TagCountResponse(id=str(t.id), name=t.name, item_count=counts.get(str(t.id), 0))
        for t in page.window
    ]
    return TagsListResponse(
        items=out, next_cursor=page.next_cursor, limit=page.limit, total=page.total
    )


async def _with_count(svc: AggregatorService, tag: Tag) -> TagCountResponse:
    counts = await tag_counts(svc, include_archived=True)
    return TagCountResponse(id=str(tag.id), name=tag.name, item_count=counts.get(str(tag.id), 0))


async def _with_change(
    svc: AggregatorService, tag: Tag, change_id: int | None
) -> TagChangedResponse:
    counted = await _with_count(svc, tag)
    return TagChangedResponse(**counted.model_dump(), change_id=change_id)


@router.post(
    "",
    expose_as_mcp_tool=True,
    summary="Create tag",
    mcp_description="Create an unused tag (201); an existing name answers that tag (200).",
    dependencies=[needs_scope("write")],
)
async def create_tag(
    svc: Agg,
    name: Annotated[str, Body(embed=True)],
) -> TagCountResponse:
    """Create a local tag."""
    tag, created = await svc.create_tag(name)
    if created:
        answer_created()
    return await _with_count(svc, tag)


@router.patch(
    "/{tag_id}",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Rename tag",
    mcp_description=(
        "Rename a tag (name: a name no other tag has; merge_tags folds into an existing one). "
        "Tags on synced provider items are refused: change those at the source."
    ),
)
async def rename_tag(
    svc: Agg,
    tag_id: str,
    name: Annotated[str, Body(embed=True)],
) -> TagChangedResponse:
    """Rename a local tag; answers it with the change that undoes it."""
    tag, change_id = await svc.rename_tag(tag_id, name)
    return await _with_change(svc, tag, change_id)


@router.post(
    "/{tag_id}/merge",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Merge tags",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Merge a tag into another existing tag (into_id): its items move over and it is gone. "
        "Answers the tag that remains."
    ),
)
async def merge_tags(
    svc: Agg,
    tag_id: str,
    into_id: Annotated[str, Body(embed=True)],
) -> TagChangedResponse:
    """Fold one local tag into another."""
    tag, change_id = await svc.merge_tags(tag_id, into_id)
    return await _with_change(svc, tag, change_id)


@router.delete(
    "/{tag_id}",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Delete tag",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Delete a tag: it is removed from every item. Tags on synced provider items are "
        "refused: change those at the source."
    ),
)
async def delete_tag(
    svc: Agg,
    tag_id: str,
) -> TagDeletedResponse:
    """Delete a local tag."""
    return TagDeletedResponse(change_id=await svc.delete_tag(tag_id))


__all__ = ["router"]
