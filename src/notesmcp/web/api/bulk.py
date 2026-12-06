"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Annotated, Literal, TypedDict

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_project_id
from notesmcp.core.models import ItemQuery
from notesmcp.services.guards import require_source
from notesmcp.services.item_queries import resolve_tag_ids
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import (
    BulkResultResponse,
    ItemQueryRequest,
)
from notesmcp.web.serialization import serialize_bulk_result

router = APIRouter(prefix="/bulk", tags=["bulk"])

# MCP tool bodies stay flat `Body(embed=True)` params: a BaseModel body would nest the
# arguments under `body: {...}` on the wire.


_Action = Literal[
    "archive", "restore", "snooze", "wake", "tag", "complete", "reopen", "move", "set_due"
]


class _Pick(TypedDict):
    query: ItemQuery | None
    ids: list[str] | None
    source: str | None
    limit: int | None


@router.post(
    "/apply",
    expose_as_mcp_tool=True,
    summary="Bulk update items",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "One action on many items: name them with ids, or pick them with query (find_items "
        "filters). archive/restore; snooze (until)/wake; complete/reopen; tag (add/remove); move "
        "(project_id, null = inbox); set_due (until, null clears). Over 1000 items is refused "
        "unless query.limit takes the first N. results: one per item, ok with previous (the "
        "value before) or error {code, message} (counted as skipped); the rest still apply."
    ),
)
async def bulk_update_items(
    action: Annotated[_Action, Body(embed=True)],
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    ids: Annotated[list[str] | None, Body(None, embed=True)] = None,
    query: Annotated[ItemQueryRequest | None, Body(None, embed=True)] = None,
    until: Annotated[str | None, Body(None, embed=True)] = None,
    add: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove: Annotated[list[str] | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> BulkResultResponse:
    """One action on the items named by ``ids`` or matched by ``query``, a result per item."""
    if (ids is None) == (query is None):
        raise ValidationError(field="ids", reason="send exactly one of ids or query")
    q: ItemQuery | None = None
    source: str | None = None
    limit: int | None = None
    if query is not None:
        tag_ids = (
            await resolve_tag_ids(svc, query.tag_ids, query.tags, check_ids=False)
            if query.tags
            else None
        )
        q, source = query.to_domain(svc.local_day, tag_ids)
        require_source(svc, source)
        limit = q.limit if "limit" in query.model_fields_set else None
    pick: _Pick = {"query": q, "ids": ids, "source": source, "limit": limit}
    if action == "archive":
        result = await svc.bulk_archive(**pick)
    elif action == "restore":
        result = await svc.bulk_restore(**pick)
    elif action == "snooze":
        if not until:
            raise ValidationError(field="until", reason="required for action=snooze")
        result = await svc.bulk_snooze(
            until=require_when("until", until, day=svc.local_day), **pick
        )
    elif action == "wake":
        result = await svc.bulk_wake(**pick)
    elif action == "complete":
        result = await svc.bulk_complete(**pick)
    elif action == "reopen":
        result = await svc.bulk_reopen(**pick)
    elif action == "move":
        result = await svc.bulk_move(project_id=as_project_id(project_id), **pick)
    elif action == "set_due":
        result = await svc.bulk_set_due(
            due=require_when("until", until, day=svc.local_day) if until else None, **pick
        )
    else:  # action == "tag" — Literal narrows the exhaustive set.
        if not add and not remove:
            raise ValidationError(field="add/remove", reason="at least one required for action=tag")
        result = await svc.bulk_tag(add=tuple(add or ()), remove=tuple(remove or ()), **pick)
    return serialize_bulk_result(result)


__all__ = ["router"]
