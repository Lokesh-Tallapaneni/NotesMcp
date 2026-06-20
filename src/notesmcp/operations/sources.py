"""Aggregator source operations."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.registry import operation
from notesmcp.serialization import (
    serialize_item,
    serialize_source_card,
    serialize_source_status,
    serialize_sync_result,
)


@operation(
    name="list_sources",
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
    description=(
        "Items where assigned_to_me=True. Optional `source` filter narrows the query to one "
        "backend. Returns {items: [...]}."
    ),
    requires_aggregator=True,
)
async def find_assigned_to_me(
    svc: AggregatorService,
    source: str | None = None,
) -> dict[str, Any]:
    """Items where assigned_to_me=True (across all sources or one)."""
    if source is not None:
        svc.require_source(source)
    items = await svc.find_assigned_to_me(source=source)
    return {"items": [serialize_item(i) for i in items]}
