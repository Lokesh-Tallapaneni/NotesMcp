"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_project_id
from notesmcp.services.guards import require_source
from notesmcp.services.item_queries import resolve_tag_ids
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import (
    BulkResultResponse,
    ItemQueryRequest,
)
from notesmcp.web.serialization import serialize_bulk_result

router = APIRouter(prefix="/bulk", tags=["bulk"])

# The three /api/v1/bulk-{snooze,archive,tag} routes are HTTP-only; switching
# from `dict[str, Any]` to a typed BaseModel body breaks no MCP wire
# contract because MCP tools don't hit them. bulk_apply IS MCP-exposed,
# so it stays on individual `Body(embed=True)` params — flat JSON is what
# MCP `tools/call` arguments look like on the wire, and a single BaseModel
# body would force callers to nest under `body: {...}`. Same split rule
# for the other MCP-visible consolidated verbs (manage_project /
# manage_dependency / manage_tag / manage_link): action typed as Literal for the
# 422-before-dispatch win, but arguments stay flat.


@router.post(
    "/apply",
    expose_as_mcp_tool=True,
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Apply one action to every item matching query (find_items filters) instead of N "
        "per-item calls. archive; snooze (until); tag (add/remove); complete (blocked tasks "
        "skipped); move (project_id, null = inbox); set_due (until, null clears). More than "
        "1000 matches is refused unless query.limit takes the first N. Items that cannot "
        "change are skipped with a reason (read_only, blocked, not_a_task, held_by_rule, "
        "conflict, not_found, or a provider error code); the rest apply."
    ),
)
async def bulk_apply(
    action: Annotated[
        Literal["archive", "snooze", "tag", "complete", "move", "set_due"], Body(embed=True)
    ],
    query: Annotated[ItemQueryRequest, Body(embed=True)],
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    until: Annotated[str | None, Body(None, embed=True)] = None,
    add: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove: Annotated[list[str] | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
) -> BulkResultResponse:
    """Consolidated bulk action (bulk_archive/snooze/tag stay HTTP-only)."""
    tag_ids = (
        await resolve_tag_ids(svc, query.tag_ids, query.tags, check_ids=False)
        if query.tags
        else None
    )
    q, source = query.to_domain(svc.local_day, tag_ids)
    require_source(svc, source)
    limit = q.limit if "limit" in query.model_fields_set else None
    if action == "archive":
        result = await svc.bulk_archive(query=q, source=source, limit=limit)
    elif action == "snooze":
        if not until:
            raise ValidationError(field="until", reason="required for action=snooze")
        result = await svc.bulk_snooze(
            query=q,
            until=require_when("until", until, day=svc.local_day),
            source=source,
            limit=limit,
        )
    elif action == "complete":
        result = await svc.bulk_complete(query=q, source=source, limit=limit)
    elif action == "move":
        result = await svc.bulk_move(
            query=q, project_id=as_project_id(project_id), source=source, limit=limit
        )
    elif action == "set_due":
        result = await svc.bulk_set_due(
            query=q,
            due=require_when("until", until, day=svc.local_day) if until else None,
            source=source,
            limit=limit,
        )
    else:  # action == "tag" — Literal narrows the exhaustive set.
        if not add and not remove:
            raise ValidationError(field="add/remove", reason="at least one required for action=tag")
        result = await svc.bulk_tag(
            query=q, add=tuple(add or ()), remove=tuple(remove or ()), source=source, limit=limit
        )
    return serialize_bulk_result(result)


__all__ = ["router"]
