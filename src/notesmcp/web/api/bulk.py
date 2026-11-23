"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_project_id
from notesmcp.operations.serialization import serialize_bulk_result
from notesmcp.services.guards import require_source
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import (
    BulkArchiveRequest,
    BulkResultResponse,
    BulkSnoozeRequest,
    BulkTagRequest,
    ItemQueryRequest,
)

router = APIRouter(prefix="/bulk", tags=["bulk"])

# The three /api/v1/bulk-{snooze,archive,tag} routes are HTTP-only; switching
# from `dict[str, Any]` to a typed BaseModel body breaks no MCP wire
# contract because MCP tools don't hit them. bulk_apply IS MCP-exposed,
# so it stays on individual `Body(embed=True)` params — flat JSON is what
# MCP `tools/call` arguments look like on the wire, and a single BaseModel
# body would force callers to nest under `body: {...}`. Same split rule
# for the other MCP-visible consolidated verbs (manage_project /
# manage_dependency / manage_label): action typed as Literal for the
# 422-before-dispatch win, but arguments stay flat.


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/snooze")
async def bulk_snooze(
    body: BulkSnoozeRequest,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> BulkResultResponse:
    """Snooze every item matching `query` until `until`. Skips read-only items per-item."""
    when = require_when("until", body.until, day=svc.local_day)
    q, source = body.query.to_domain(svc.local_day)
    result = await svc.bulk_snooze(query=q, until=when, source=source)
    return serialize_bulk_result(result)


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/archive")
async def bulk_archive(
    body: BulkArchiveRequest,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> BulkResultResponse:
    """Archive every item matching `query`. Skips read-only items per-item."""
    q, source = body.query.to_domain(svc.local_day)
    result = await svc.bulk_archive(query=q, source=source)
    return serialize_bulk_result(result)


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/tag")
async def bulk_tag(
    body: BulkTagRequest,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> BulkResultResponse:
    """Add and/or remove tags on every item matching `query`. Skips read-only items per-item."""
    q, source = body.query.to_domain(svc.local_day)
    result = await svc.bulk_tag(
        query=q,
        add=tuple(body.add or ()),
        remove=tuple(body.remove or ()),
        source=source,
    )
    return serialize_bulk_result(result)


@router.post(
    "/apply",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Apply one action to every item matching a query (same fields as "
        "find_items). Use instead of calling a per-item tool N times.\n"
        "- action=archive: archive matches\n"
        "- action=snooze: needs until (ISO/natural language)\n"
        "- action=tag: needs add and/or remove tag lists\n"
        "- action=complete: mark matching tasks done (blocked ones are skipped)\n"
        "- action=move: needs project_id (null moves them to the inbox)\n"
        "- action=set_due: needs until (null clears the due date)\n"
        "At most 1000 items per call: set query.limit to take only the first N matches (in "
        "query order); without it more than 1000 matches is refused. An item that cannot be "
        "changed is skipped and the rest still apply: reason read_only (provider item), "
        "blocked, not_a_task, held_by_rule (one of your agent rules), conflict or not_found. "
        "Returns {matched, applied, applied_ids, skipped, skipped_items (first 50), "
        "duration_ms}. Example: {action: 'tag', query: {is_task: true}, add: ['triage']}."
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
    q, source = query.to_domain(svc.local_day)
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
