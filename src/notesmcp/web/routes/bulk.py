"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.operations.serialization import item_query_from_request, serialize_bulk_result
from notesmcp.web.guards import require_aggregator
from notesmcp.web.schemas import BulkResultResponse

router = APIRouter(tags=["bulk"])


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/api/bulk-snooze")
async def bulk_snooze(
    request: Request,
    query: Annotated[dict[str, Any], Body(embed=True)],
    until: Annotated[str, Body(embed=True)],
) -> BulkResultResponse:
    """Snooze every item matching `query` until `until`. Skips read-only items per-item."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="bulk_snooze"
    )
    when = require_when("until", until)
    q, source = item_query_from_request(query)
    result = await svc.bulk_snooze(query=q, until=when, source=source)
    return serialize_bulk_result(result)


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/api/bulk-archive")
async def bulk_archive(
    request: Request,
    query: Annotated[dict[str, Any], Body(embed=True)],
) -> BulkResultResponse:
    """Archive every item matching `query`. Skips read-only items per-item."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="bulk_archive"
    )
    q, source = item_query_from_request(query)
    result = await svc.bulk_archive(query=q, source=source)
    return serialize_bulk_result(result)


# HTTP-only (folded into bulk_apply on the MCP surface).
@router.post("/api/bulk-tag")
async def bulk_tag(
    request: Request,
    query: Annotated[dict[str, Any], Body(embed=True)],
    add: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> BulkResultResponse:
    """Add and/or remove tags on every item matching `query`. Skips read-only items per-item."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="bulk_tag"
    )
    q, source = item_query_from_request(query)
    result = await svc.bulk_tag(
        query=q,
        add=tuple(add or ()),
        remove=tuple(remove or ()),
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
    action: Annotated[str, Body(embed=True)],
    query: Annotated[dict[str, Any], Body(embed=True)],
    until: Annotated[str | None, Body(None, embed=True)] = None,
    add: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> BulkResultResponse:
    """Consolidated bulk action (bulk_archive/snooze/tag stay HTTP-only)."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="bulk_apply"
    )
    q, source = item_query_from_request(query)
    if action == "archive":
        result = await svc.bulk_archive(query=q, source=source)
    elif action == "snooze":
        if not until:
            raise ValidationError(field="until", reason="required for action=snooze")
        result = await svc.bulk_snooze(query=q, until=require_when("until", until), source=source)
    elif action == "tag":
        if not add and not remove:
            raise ValidationError(field="add/remove", reason="at least one required for action=tag")
        result = await svc.bulk_tag(
            query=q, add=tuple(add or ()), remove=tuple(remove or ()), source=source
        )
    else:
        raise ValidationError(field="action", reason="must be one of archive|snooze|tag")
    return serialize_bulk_result(result)


__all__ = ["router"]
