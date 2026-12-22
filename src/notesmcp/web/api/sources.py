"""Sources: list them, read one, ping one, sync, and the remote attachment proxy.

* ``GET /api/v1/sources`` lists every source with the database's state and this server's id;
  ``GET /api/v1/sources/{name}`` is one source's snapshot from the cache, and with ``live=true``
  also pings its provider (admin key).
* ``GET /api/v1/health`` is the HTTP-only health summary the Android app polls.
* ``POST /api/v1/sources/sync`` syncs every source, or the one named in ``source``.
* ``/api/v1/sources/{name}/attachment/{id}`` serves a provider's attachment (embedded Azure
  images).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from typing import Annotated, Any

from veloce import APIRouter, Body, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.security.scope import require_scope
from notesmcp.services import sources as service
from notesmcp.services.guards import require_source
from notesmcp.web.background import spawn_background
from notesmcp.web.deps import Agg, Flag, needs_scope, read_flag
from notesmcp.web.schemas import (
    ErrorResponse,
    HealthCheckResponse,
    HealthResponse,
    SourcesListResponse,
    SourceStatusResponse,
    SyncResultResponse,
    SyncResultsMapResponse,
    SyncRulesResponse,
)
from notesmcp.web.serialization import (
    serialize_source_card,
    serialize_source_status,
    serialize_sync_result,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sources", tags=["sources"])
health_router = APIRouter(prefix="/health", tags=["sources"])
routers = (router, health_router)


# --- Browser / dashboard helpers -------------------------------------------


# Agents read the same facts from list_sources.
@health_router.get("", summary="Server health")
async def get_health(agg: Agg) -> HealthResponse:
    """Database and per-source health."""
    report = asdict(await service.health_report(agg))
    return HealthResponse(
        **report,
        idempotency_ttl_days=agg.settings.idempotency_ttl_days,
        instance_id=await service.instance_id(agg),
    )


async def _attachment_response(agg: AggregatorService, name: str, attachment_id: str) -> Response:
    content, content_type = await service.fetch_attachment(agg, name, attachment_id)
    # CSP `sandbox` neutralises any script that gets through; nosniff stops the browser
    # re-sniffing into something more permissive; `private` because the bytes are tied to the
    # stored credentials.
    return Response(
        body=content,
        content_type=content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/{name}/attachment/{attachment_id}",
    responses={
        400: {"model": ErrorResponse, "description": "not an attachment id the source issues"},
        409: {"model": ErrorResponse, "description": "the source is not configured"},
        501: {"model": ErrorResponse, "description": "the source has no attachments to fetch"},
        502: {"model": ErrorResponse, "description": "upstream fetch failed"},
    },
)
async def source_attachment(agg: Agg, name: str, attachment_id: str) -> Response:
    """Stream a remote item's attachment with the source's stored credentials."""
    return await _attachment_response(agg, name, attachment_id)


# A sync request waits this long for the provider, then answers "running" and lets the sync
# finish in the background; callers poll source status. Keeps requests inside client and proxy
# timeouts however slow the provider is.
SYNC_INLINE_WAIT_SECS = 0.9
_RUNNING = SyncResultResponse(
    items_upserted=0, items_deleted=0, duration_ms=0, outcome="running", error=None
)


async def _await_briefly(task: asyncio.Task[Any], wait_secs: float) -> Any | None:
    """Result of ``task`` if it finishes within ``wait_secs`` (exceptions propagate), else None."""
    done, _ = await asyncio.wait({task}, timeout=wait_secs)
    return task.result() if done else None


async def _sync_one(
    request: Request, agg: AggregatorService, name: str, wait: bool
) -> SyncResultResponse:
    """Sync one source; its result if quick (and ``wait``), else outcome ``running``."""
    require_source(agg, name, enabled=True)
    task = spawn_background(request.app, agg.sync_source(name))
    result = await _await_briefly(task, SYNC_INLINE_WAIT_SECS) if wait else None
    return _RUNNING if result is None else serialize_sync_result(result)


async def _sync_all(request: Request, agg: AggregatorService, wait: bool) -> SyncResultsMapResponse:
    """Fan-out sync across every configured remote source; slow syncs finish in the background."""
    targets = agg.sync_all_targets()
    task = spawn_background(request.app, agg.sync_all())
    results = await _await_briefly(task, SYNC_INLINE_WAIT_SECS) if wait else None
    if results is None:
        return SyncResultsMapResponse(results=dict.fromkeys(targets, _RUNNING))
    return SyncResultsMapResponse(
        results={n: serialize_sync_result(r) for n, r in results.items()},
    )


# --- MCP-exposed tools -----------------------------------------------------


@router.get(
    "",
    expose_as_mcp_tool=True,
    summary="List sources",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Configured sources: every source with counts, last sync age, state (ok, stale, "
        "failing, never_synced, not_configured) and when a rate limit frees up, plus the "
        "database's state and instance_id (the same value means the same server). source "
        "narrows it to one; live=true with source also pings that provider and answers "
        "`live` {healthy, latency_ms, exc_class, warnings} (admin key)."
    ),
)
async def list_sources(
    agg: Agg, source: str | None = None, live: bool = False
) -> SourcesListResponse:
    """Every configured source as a card, or one; the database's state and this server's id."""
    if live:
        require_scope("admin")  # a live ping calls the provider, the same bar as sync
        if source is None:
            raise ValidationError(field="source", reason="a live ping names one source")
    if source is not None:
        require_source(agg, source, enabled=True)
    database = await service.database_state(agg)
    cards = [c for c in await agg.list_sources() if source is None or c.name == source]
    rows = [serialize_source_card(c) for c in cards]
    if live and source is not None:
        rows = [row.model_copy(update={"live": await _ping(agg, source)}) for row in rows]
    return SourcesListResponse.whole(
        rows, database=database, instance_id=await service.instance_id(agg)
    )


async def _ping(agg: AggregatorService, name: str) -> HealthCheckResponse:
    hc = await agg.source_health_check(name)
    return HealthCheckResponse(
        healthy=hc.healthy,
        latency_ms=hc.latency_ms,
        exc_class=hc.exc_class,
        warnings=list(hc.warnings),
    )


# HTTP only, for the web: agents read one source with list_sources(source=...).
@router.get("/{name}", summary="Get a source")
async def get_source(agg: Agg, name: str, live: bool = False) -> SourceStatusResponse:
    """One source's status from the cache, and with ``live`` a ping of its provider."""
    if live:
        require_scope("admin")  # a live ping calls the provider, the same bar as sync
    require_source(agg, name, enabled=True)
    status = serialize_source_status(await agg.source_status(name))
    if not live:
        return status
    return status.model_copy(update={"live": await _ping(agg, name)})


@router.post(
    "/sync",
    expose_as_mcp_tool=True,
    summary="Sync sources",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Sync every remote source (default) or the one named (admin key). A sync longer than "
        "about a second continues in the background with outcome 'running' (wait=false "
        "returns that at once); follow it with list_sources(source=...)."
    ),
    dependencies=[needs_scope("admin")],
)
async def sync_sources(
    request: Request,
    agg: Agg,
    source: Annotated[str | None, Body(None, embed=True)] = None,
    wait: Annotated[Flag, Body(True, embed=True)] = True,
) -> SyncResultsMapResponse:
    """The one sync: every source or one, waiting briefly for the result unless ``wait`` is false.

    ``source`` omitted, ``null``, or ``"all"`` fans out across every source;
    a name syncs just that one.
    """
    waits = read_flag(wait, "wait", True)
    if source in (None, "", "all"):
        return await _sync_all(request, agg, waits)
    assert source is not None  # narrowed by the branch above
    return SyncResultsMapResponse(results={source: await _sync_one(request, agg, source, waits)})


@router.get("/sync-rules")
async def api_sync_rules(agg: Agg) -> SyncRulesResponse:
    """How syncing is configured (read-only; changed with NOTESMCP_* settings)."""
    settings = agg.settings
    return SyncRulesResponse(
        interval_secs=settings.background_sync_interval_secs,
        background_sync=settings.stdio_background_sync,
        archive_retention_days=settings.archive_retention_days,
        env_var="NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS",
    )


__all__ = ["router"]
