"""Aggregator source operations."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.operations.serialization import (
    serialize_item,
    serialize_source_card,
    serialize_source_status,
    serialize_sync_result,
)
from notesmcp.web.guards import require_aggregator

router = APIRouter(tags=["sources"])


# HTTP-only (folded into sources on the MCP surface).
@router.post("/api/list-sources")
async def list_sources(request: Request) -> dict[str, Any]:
    """List configured sources with identity, item totals, last sync, and health."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="list_sources"
    )
    cards = await svc.list_sources()
    return {"sources": [serialize_source_card(c) for c in cards]}


# HTTP-only (folded into sources on the MCP surface).
@router.post("/api/source-status")
async def source_status(request: Request, name: str) -> dict[str, Any]:
    """Per-source diagnostic snapshot. No API call."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="source_status"
    )
    svc.require_source(name)
    status = await svc.source_status(name)
    return serialize_source_status(status)


# HTTP-only (folded into sync on the MCP surface).
@router.post("/api/sync-source")
async def sync_source(request: Request, name: str) -> dict[str, Any]:
    """Manually trigger a sync for one source."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="sync_source"
    )
    svc.require_source(name)
    result = await svc.sync_source(name)
    return serialize_sync_result(result)


# HTTP-only (folded into sync on the MCP surface).
@router.post("/api/sync-all")
async def sync_all(request: Request) -> dict[str, Any]:
    """Fan-out sync across every configured remote source."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="sync_all"
    )
    results = await svc.sync_all()
    return {"results": {n: serialize_sync_result(r) for n, r in results.items()}}


# HTTP-only (folded into sources on the MCP surface).
@router.post("/api/source-health-check")
async def source_health_check(request: Request, name: str) -> dict[str, Any]:
    """Force a live health check on one source."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="source_health_check"
    )
    svc.require_source(name)
    hc = await svc.source_health_check(name)
    return {"healthy": hc.healthy, "latency_ms": hc.latency_ms, "exc_class": hc.exc_class}


# HTTP-only (agents use find_items instead — this is a UI convenience endpoint).
@router.post("/api/find-assigned-to-me")
async def find_assigned_to_me(
    request: Request,
    source: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Items where assigned_to_me=True (across all sources or one)."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="find_assigned_to_me"
    )
    if source is not None:
        svc.require_source(source)
    limit = max(1, min(limit, 500))
    items = await svc.find_assigned_to_me(source=source)
    window = items[offset : offset + limit]
    return {
        "items": [serialize_item(i) for i in window],
        "truncated": len(items) > offset + limit,
    }


@router.post(
    "/api/sources",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Inspect configured sources at three detail levels via one tool.\n"
        "- detail=summary (default): every source's name/identity/is_remote/"
        "items_total/assigned_to_me/last_sync_age/health\n"
        "- detail=status: one source's diagnostic snapshot (needs name; no API call)\n"
        "- detail=health: force a live API ping for one source (needs name)\n"
        "Example: overview → {}; ping github → {detail: 'health', name: 'github'}."
    ),
)
async def sources(
    request: Request,
    detail: str = "summary",
    name: str | None = None,
) -> dict[str, Any]:
    """Consolidated source inspector (list/status/health stay HTTP-only)."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="sources")
    if detail == "summary":
        cards = await svc.list_sources()
        return {"sources": [serialize_source_card(c) for c in cards]}
    if not name:
        raise ValidationError(field="name", reason=f"required for detail={detail}")
    svc.require_source(name)
    if detail == "status":
        return serialize_source_status(await svc.source_status(name))
    if detail == "health":
        hc = await svc.source_health_check(name)
        return {"healthy": hc.healthy, "latency_ms": hc.latency_ms, "exc_class": hc.exc_class}
    raise ValidationError(field="detail", reason="must be one of summary|status|health")


@router.post(
    "/api/sync",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Trigger a sync. Pass source='all' (default) to fan out across every "
        "configured remote source, or a source name to sync just one. Returns "
        "{results: {name -> SyncResult}}. Example: sync github → {source: 'github'}."
    ),
)
async def sync(
    request: Request,
    source: Annotated[str | None, Body(None, embed=True)] = None,
) -> dict[str, Any]:
    """Consolidated sync (sync_all/sync_source stay HTTP-only).

    ``source`` omitted, ``None``, or ``"all"`` fans out across every source;
    a name syncs just that one. (Kept None-tolerant because Veloce does not
    propagate the Body default into the MCP tool schema.)
    """
    svc: AggregatorService = require_aggregator(request.app.state.service, what="sync")
    if source in (None, "", "all"):
        results = await svc.sync_all()
        return {"results": {n: serialize_sync_result(r) for n, r in results.items()}}
    assert source is not None  # narrowed by the branch above
    svc.require_source(source)
    result = await svc.sync_source(source)
    return {"results": {source: serialize_sync_result(result)}}


__all__ = ["router"]
