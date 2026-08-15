"""Aggregator source operations."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import Body

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.operations.serialization import (
    serialize_item,
    serialize_source_card,
    serialize_source_status,
    serialize_sync_result,
)
from notesmcp.registry import operation


@operation(
    name="list_sources",
    expose_as_mcp_tool=False,  # folded into sources/sync; HTTP route retained
    description=(
        "List configured sources with name / identity / is_remote / items_total / "
        "assigned_to_me / last_sync_age_secs / health / error. Use to see what's wired."
    ),
    requires_aggregator=True,
)
async def list_sources(svc: AggregatorService) -> dict[str, Any]:
    """List configured sources with identity, item totals, last sync, and health."""
    cards = await svc.list_sources()
    return {"sources": [serialize_source_card(c) for c in cards]}


@operation(
    name="source_status",
    expose_as_mcp_tool=False,  # folded into sources/sync; HTTP route retained
    description=(
        "Per-source diagnostic snapshot: last_sync_at, items_cached, rate-limit, last error. "
        "No API call. Pass the source name (e.g. 'github')."
    ),
    requires_aggregator=True,
)
async def source_status(svc: AggregatorService, name: str) -> dict[str, Any]:
    """Per-source diagnostic snapshot. No API call."""
    svc.require_source(name)
    status = await svc.source_status(name)
    return serialize_source_status(status)


@operation(
    name="sync_source",
    expose_as_mcp_tool=False,  # folded into sources/sync; HTTP route retained
    description=(
        "Manually trigger a sync for one source. Returns the SyncResult once the sync "
        "completes. Pass the source name."
    ),
    requires_aggregator=True,
)
async def sync_source(svc: AggregatorService, name: str) -> dict[str, Any]:
    """Manually trigger a sync for one source."""
    svc.require_source(name)
    result = await svc.sync_source(name)
    return serialize_sync_result(result)


@operation(
    name="sync_all",
    expose_as_mcp_tool=False,  # folded into sources/sync; HTTP route retained
    description=(
        "Fan-out sync across every configured remote source. Returns "
        "{results: {name -> SyncResult}}."
    ),
    requires_aggregator=True,
)
async def sync_all(svc: AggregatorService) -> dict[str, Any]:
    """Fan-out sync across every configured remote source."""
    results = await svc.sync_all()
    return {"results": {n: serialize_sync_result(r) for n, r in results.items()}}


@operation(
    name="source_health_check",
    expose_as_mcp_tool=False,  # folded into sources/sync; HTTP route retained
    description=(
        "Force a live API ping for one source. Returns {healthy, latency_ms, exc_class}. "
        "Pass the source name."
    ),
    requires_aggregator=True,
)
async def source_health_check(svc: AggregatorService, name: str) -> dict[str, Any]:
    """Force a live health check on one source."""
    svc.require_source(name)
    hc = await svc.source_health_check(name)
    return {"healthy": hc.healthy, "latency_ms": hc.latency_ms, "exc_class": hc.exc_class}


@operation(
    name="find_assigned_to_me",
    expose_as_mcp_tool=False,  # HTTP-only; agents use find_items/sources instead
    description=(
        "Items where assigned_to_me=True. Optional `source` filter narrows the "
        "query to one backend. Paginated: limit/offset (defaults: 100/0); "
        "response carries `truncated` when more rows exist."
    ),
    requires_aggregator=True,
)
async def find_assigned_to_me(
    svc: AggregatorService,
    source: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Items where assigned_to_me=True (across all sources or one)."""
    if source is not None:
        svc.require_source(source)
    limit = max(1, min(limit, 500))
    items = await svc.find_assigned_to_me(source=source)
    window = items[offset : offset + limit]
    return {
        "items": [serialize_item(i) for i in window],
        "truncated": len(items) > offset + limit,
    }


@operation(
    name="sources",
    description=(
        "Inspect configured sources at three detail levels via one tool.\n"
        "- detail=summary (default): every source's name/identity/is_remote/"
        "items_total/assigned_to_me/last_sync_age/health\n"
        "- detail=status: one source's diagnostic snapshot (needs name; no API call)\n"
        "- detail=health: force a live API ping for one source (needs name)\n"
        "Example: overview → {}; ping github → {detail: 'health', name: 'github'}."
    ),
    requires_aggregator=True,
)
async def sources(
    svc: AggregatorService,
    detail: str = "summary",
    name: str | None = None,
) -> dict[str, Any]:
    """Consolidated source inspector (list/status/health stay HTTP-only)."""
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


@operation(
    name="sync",
    description=(
        "Trigger a sync. Pass source='all' (default) to fan out across every "
        "configured remote source, or a source name to sync just one. Returns "
        "{results: {name -> SyncResult}}. Example: sync github → {source: 'github'}."
    ),
    requires_aggregator=True,
)
async def sync(
    svc: AggregatorService,
    source: Annotated[str | None, Body(None, embed=True)] = None,
) -> dict[str, Any]:
    """Consolidated sync (sync_all/sync_source stay HTTP-only).

    ``source`` omitted, ``None``, or ``"all"`` fans out across every source;
    a name syncs just that one. (Kept None-tolerant because Veloce does not
    propagate the Body default into the MCP tool schema.)
    """
    if source in (None, "", "all"):
        results = await svc.sync_all()
        return {"results": {n: serialize_sync_result(r) for n, r in results.items()}}
    assert source is not None  # narrowed by the branch above
    svc.require_source(source)
    result = await svc.sync_source(source)
    return {"results": {source: serialize_sync_result(result)}}
