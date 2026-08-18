"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.operations.serialization import serialize_bulk_result
from notesmcp.web.guards import require_aggregator
from notesmcp.web.schemas import (
    BulkArchiveRequest,
    BulkResultResponse,
    BulkSnoozeRequest,
    BulkTagRequest,
    ItemQueryRequest,
)

router = APIRouter(tags=["bulk"])

# The three /api/bulk-{snooze,archive,tag} routes are HTTP-only; switching
# from `dict[str, Any]` to a typed BaseModel body breaks no MCP wire
# contract because MCP tools don't hit them. bulk_apply IS MCP-exposed,
# so it stays on individual `Body(embed=True)` params — flat JSON is what
# MCP `tools/call` arguments look like on the wire, and a single BaseModel
# body would force callers to nest under `body: {...}`. Same split rule
# for the other MCP-visible consolidated verbs (manage_project /
# manage_dependency / manage_label): action typed as Literal for the
# 422-before-dispatch win, but arguments stay flat.


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/api/bulk-snooze")
async def bulk_snooze(request: Request, body: BulkSnoozeRequest) -> BulkResultResponse:
    """Snooze every item matching `query` until `until`. Skips read-only items per-item."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="bulk_snooze")
    when = require_when("until", body.until)
    q, source = body.query.to_domain()
    result = await svc.bulk_snooze(query=q, until=when, source=source)
    return serialize_bulk_result(result)


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/api/bulk-archive")
async def bulk_archive(request: Request, body: BulkArchiveRequest) -> BulkResultResponse:
    """Archive every item matching `query`. Skips read-only items per-item."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="bulk_archive")
    q, source = body.query.to_domain()
    result = await svc.bulk_archive(query=q, source=source)
    return serialize_bulk_result(result)


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/api/bulk-tag")
async def bulk_tag(request: Request, body: BulkTagRequest) -> BulkResultResponse:
    """Add and/or remove tags on every item matching `query`. Skips read-only items per-item."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="bulk_tag")
    q, source = body.query.to_domain()
    result = await svc.bulk_tag(
        query=q,
        add=tuple(body.add or ()),
        remove=tuple(body.remove or ()),
        source=source,
    )
    return serialize_bulk_result(result)


@router.post(
    "/api/bulk-apply",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Apply one action to every item matching a query (same fields as "
        "find_items). Use instead of calling a per-item tool N times.\n"
        "- action=archive: archive matches\n"
        "- action=snooze: needs until (ISO/natural language)\n"
        "- action=tag: needs add and/or remove tag lists\n"
        "Remote (read-only) items are skipped per-item with reason='read_only'. "
        "Returns {matched, applied, skipped, skipped_items, duration_ms}. "
        "Example: {action: 'tag', query: {is_task: true}, add: ['triage']}."
    ),
)
async def bulk_apply(
    request: Request,
    action: Annotated[Literal["archive", "snooze", "tag"], Body(embed=True)],
    query: Annotated[ItemQueryRequest, Body(embed=True)],
    until: Annotated[str | None, Body(None, embed=True)] = None,
    add: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> BulkResultResponse:
    """Consolidated bulk action (bulk_archive/snooze/tag stay HTTP-only)."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="bulk_apply")
    q, source = query.to_domain()
    if action == "archive":
        result = await svc.bulk_archive(query=q, source=source)
    elif action == "snooze":
        if not until:
            raise ValidationError(field="until", reason="required for action=snooze")
        result = await svc.bulk_snooze(query=q, until=require_when("until", until), source=source)
    else:  # action == "tag" — Literal narrows the exhaustive set.
        if not add and not remove:
            raise ValidationError(field="add/remove", reason="at least one required for action=tag")
        result = await svc.bulk_tag(
            query=q, add=tuple(add or ()), remove=tuple(remove or ()), source=source
        )
    return serialize_bulk_result(result)


__all__ = ["router"]
