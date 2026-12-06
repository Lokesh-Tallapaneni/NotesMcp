"""Sources: list them, read one, ping one, sync, and the remote attachment proxy.

* ``GET /api/v1/sources`` lists every source; ``GET /api/v1/sources/{name}`` is one source's
  snapshot from the cache; ``GET /api/v1/sources/{name}/health`` pings its provider.
* ``POST /api/v1/sources/sync`` syncs every source, or the one named in ``source``.
* ``/api/v1/sources/{name}/attachment/{id}`` serves a provider's attachment (embedded Azure
  images).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from typing import Annotated, Any

from veloce import APIRouter, Body, Depends, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import require_scope
from notesmcp.services import sources as service
from notesmcp.web.api.events import _spawn_bg
from notesmcp.web.deps import get_aggregator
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

# Querystring params we allow to round-trip from the description-rewritten URL
# back to the Azure attachment endpoint. Anything else gets stripped to avoid
# reflecting attacker-controlled data into the response.


router = APIRouter(prefix="/sources", tags=["sources"])
health_router = APIRouter(prefix="/health", tags=["sources"])
routers = (router, health_router)


_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


# --- Browser / dashboard helpers -------------------------------------------


@health_router.get(
    "",
    expose_as_mcp_tool=True,
    summary="Server health",
    mcp_description=(
        "Server health: database, each source's state, sources missing credentials, and "
        "instance_id (the same value means the same server)."
    ),
)
async def get_health(agg: _Agg) -> HealthResponse:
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
async def source_attachment(agg: _Agg, name: str, attachment_id: str) -> Response:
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
    agg.require_source(name)
    task = _spawn_bg(request.app, agg.sync_source(name))
    result = await _await_briefly(task, SYNC_INLINE_WAIT_SECS) if wait else None
    return _RUNNING if result is None else serialize_sync_result(result)


async def _sync_all(request: Request, agg: AggregatorService, wait: bool) -> SyncResultsMapResponse:
    """Fan-out sync across every configured remote source; slow syncs finish in the background."""
    task = _spawn_bg(request.app, agg.sync_all())
    results = await _await_briefly(task, SYNC_INLINE_WAIT_SECS) if wait else None
    if results is None:
        return SyncResultsMapResponse(results={"all": _RUNNING})
    return SyncResultsMapResponse(
        results={n: serialize_sync_result(r) for n, r in results.items()},
    )


# --- MCP-exposed consolidated tools ----------------------------------------


# `sources` returns different response shapes depending on ``detail`` (summary
# → SourcesListResponse, status → SourceStatusResponse, health →
# HealthCheckResponse). The response type stays dict[str, Any] here because
@router.get(
    "",
    expose_as_mcp_tool=True,
    summary="List sources",
    mcp_description=(
        "Configured sources: every source with counts, last sync age and state (ok, stale, "
        "failing, never_synced, not_configured)."
    ),
)
async def list_sources(agg: _Agg) -> SourcesListResponse:
    """Every configured source as a card."""
    cards = await agg.list_sources()
    return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])


@router.get(
    "/{name}",
    expose_as_mcp_tool=True,
    summary="Get a source",
    mcp_description=(
        "One source's snapshot: cache counts, last sync and state, without calling the provider."
    ),
)
async def get_source(agg: _Agg, name: str) -> SourceStatusResponse:
    """One source's status from the cache."""
    agg.require_source(name)
    return serialize_source_status(await agg.source_status(name))


@router.get(
    "/{name}/health",
    expose_as_mcp_tool=True,
    summary="Check a source's health",
    mcp_annotations={"openWorldHint": True},
    mcp_description="A live API ping of one source (needs an admin key).",
)
async def check_source_health(agg: _Agg, name: str) -> HealthCheckResponse:
    """Ping the provider behind one source."""
    # A live provider ping behind a GET: the same bar as sync (checked here, not as a route
    # dependency, so MCP callers are covered too).
    require_scope("admin")
    agg.require_source(name)
    hc = await agg.source_health_check(name)
    return HealthCheckResponse(
        healthy=hc.healthy,
        latency_ms=hc.latency_ms,
        exc_class=hc.exc_class,
        warnings=list(hc.warnings),
    )


@router.post(
    "/sync",
    expose_as_mcp_tool=True,
    summary="Sync sources",
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Sync every remote source (default) or the one named. A sync longer than about a "
        "second continues in the background with outcome 'running' (wait=false returns that "
        "at once); follow it with get_source."
    ),
)
async def sync_sources(
    request: Request,
    agg: _Agg,
    source: Annotated[str | None, Body(None, embed=True)] = None,
    wait: Annotated[bool, Body(True, embed=True)] = True,
) -> SyncResultsMapResponse:
    """The one sync: every source or one, waiting briefly for the result unless ``wait`` is false.

    ``source`` omitted, ``None``, or ``"all"`` fans out across every source;
    a name syncs just that one. (Kept None-tolerant because Veloce does not
    propagate the Body default into the MCP tool schema.)
    """
    # An MCP tool checks scope in its body: a route that declares dependencies runs its handler
    # over MCP without the calling key, so `needs_scope` must not be used on an MCP tool.
    require_scope("admin")
    if source in (None, "", "all"):
        return await _sync_all(request, agg, wait)
    assert source is not None  # narrowed by the branch above
    return SyncResultsMapResponse(results={source: await _sync_one(request, agg, source, wait)})


@router.get("/sync-rules")
async def api_sync_rules(agg: _Agg) -> SyncRulesResponse:
    """How syncing is configured (read-only; changed with NOTESMCP_* settings)."""
    settings = agg.settings
    return SyncRulesResponse(
        interval_secs=settings.background_sync_interval_secs,
        background_sync=settings.stdio_background_sync,
        archive_retention_days=settings.archive_retention_days,
        env_var="NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS",
    )


__all__ = ["router"]
