"""Source management surface — listing, sync, health, and the Azure attachment proxy.

Two coexisting shapes:

* GET/POST convenience routes for the browser and legacy scripts
  (``/api/v1/sources``, ``/api/v1/sources/list``, ``/api/v1/sources/status``,
  ``/api/v1/sources/sync-source``, ``/api/v1/sources/sync-all/wait``,
  ``/api/v1/sources/health-check``,
  ``/api/v1/sources/assigned-to-me``, plus ``/api/v1/sources/backend-status`` for the header
  icon and ``/api/v1/sources/azure/attachment/{id}`` for embedded images).
* Two MCP-exposed tools (``sources`` and ``sync``) that fold the read/health
  helpers and the sync fan-out into single tools the LLM can call.

Per-backend synchronous ``/api/v1/sources/{name}/sync`` + ``/sync-status`` live
in ``web/api/backends.py`` — one place per concrete backend so a grep for
``/api/v1/sources/github/sync`` finds the code that answers it. The old
parametric ``/api/v1/sources/{name}/sync`` (fire-and-forget 202) was retired to
resolve the duplicate-route registration (audit C2).

``/api/v1/sources/sync-all`` stays here — it fan-outs via the background
semaphore and there is no per-backend equivalent.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from typing import Annotated, Any

from veloce import APIRouter, Body, Depends, JSONResponse, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.operations.serialization import (
    serialize_items_page,
    serialize_source_card,
    serialize_source_status,
    serialize_sync_result,
)
from notesmcp.security.scope import require_scope
from notesmcp.services import sources as service
from notesmcp.services.pagination import clip_limit, clip_offset
from notesmcp.web.api.events import _spawn_bg
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import (
    BackendStatusResponse,
    ErrorResponse,
    HealthCheckResponse,
    HealthResponse,
    ItemsListResponse,
    SourcesListResponse,
    SourceStatusResponse,
    SyncResultResponse,
    SyncResultsMapResponse,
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
    mcp_description=(
        "Server health in one call: database reachable, each source's state (ok, stale, "
        "failing, not_configured), which sources still need credentials, and instance_id "
        "(this server's stable random id: the same value means the same server)."
    ),
)
async def health(agg: _Agg) -> HealthResponse:
    """Database and per-source health."""
    report = asdict(await service.health_report(agg))
    return HealthResponse(
        **report,
        idempotency_ttl_days=agg.settings.idempotency_ttl_days,
        instance_id=await service.instance_id(agg),
    )


@router.get("/backend-status")
async def api_backend_status(request: Request) -> BackendStatusResponse:
    """Compact sync-status feed for the header icon on every page."""
    return BackendStatusResponse(**asdict(await service.backend_status(request.app.state.service)))


@router.get("")
async def api_list_sources(agg: _Agg) -> SourcesListResponse:
    """Return per-source dashboard cards (aggregator-only; HTTP-only)."""
    cards = await agg.list_sources()
    return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])


@router.get(
    "/azure/attachment/{attachment_id}",
    responses={
        400: {"model": ErrorResponse, "description": "attachment_id not a UUID"},
        502: {"model": ErrorResponse, "description": "upstream Azure fetch failed"},
        503: {"model": ErrorResponse, "description": "azure source not configured"},
    },
)
async def azure_attachment(agg: _Agg, attachment_id: str) -> Response:
    """Stream an Azure DevOps work-item attachment with the configured PAT.

    Embedded ``<img>`` tags in Azure descriptions get rewritten to this path at ingestion; the
    request is re-issued with auth so the browser can render images that would otherwise 401.
    """
    try:
        content, content_type = await service.fetch_azure_attachment(agg, attachment_id)
    except service.InvalidAttachmentId:
        return JSONResponse(
            {"code": "invalid_attachment_id", "message": "expected a UUID"}, status_code=400
        )
    except service.AzureUnconfigured:
        return JSONResponse(
            {"code": "azure_unconfigured", "message": "azure source not configured"},
            status_code=503,
        )
    except service.AttachmentFetchFailed:
        return JSONResponse(
            {"code": "attachment_fetch_failed", "message": "upstream fetch failed"},
            status_code=502,
        )
    # CSP `sandbox` neutralises any script that gets through; nosniff stops the browser
    # re-sniffing into something more permissive; `private` because the bytes are tied to the PAT.
    return Response(
        body=content,
        content_type=content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/sync-all", dependencies=[needs_scope("admin")])
async def api_sync_all(request: Request, agg: _Agg) -> Response:
    """Fan-out sync across every source, fire-and-forget (returns 202).

    No response body → no pydantic model.
    """
    _spawn_bg(request.app, agg.sync_all())
    return Response(status_code=202)


# --- Aggregator read/health helpers (HTTP-only) ----------------------------


# HTTP-only (folded into `sources` on the MCP surface).
@router.post("/list")
async def list_sources(agg: _Agg) -> SourcesListResponse:
    """List configured sources with identity, item totals, last sync, and health."""
    cards = await agg.list_sources()
    return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])


# HTTP-only (folded into `sources` on the MCP surface).
@router.post("/status")
async def source_status(
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
) -> SourceStatusResponse:
    """Per-source diagnostic snapshot. No API call."""
    agg.require_source(name)
    status = await agg.source_status(name)
    return serialize_source_status(status)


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


# HTTP-only (folded into `sync` on the MCP surface).
@router.post("/sync-source", dependencies=[needs_scope("admin")])
async def sync_source(
    request: Request,
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
) -> SyncResultResponse:
    """Start a sync for one source; returns its result if quick, else outcome ``running``."""
    agg.require_source(name)
    task = _spawn_bg(request.app, agg.sync_source(name))
    result = await _await_briefly(task, SYNC_INLINE_WAIT_SECS)
    return _RUNNING if result is None else serialize_sync_result(result)


# HTTP-only (folded into `sync` on the MCP surface).
@router.post("/sync-all/wait", dependencies=[needs_scope("admin")])
async def sync_all(request: Request, agg: _Agg) -> SyncResultsMapResponse:
    """Fan-out sync across every configured remote source; slow syncs finish in the background."""
    task = _spawn_bg(request.app, agg.sync_all())
    results = await _await_briefly(task, SYNC_INLINE_WAIT_SECS)
    if results is None:
        return SyncResultsMapResponse(results={"all": _RUNNING})
    return SyncResultsMapResponse(
        results={n: serialize_sync_result(r) for n, r in results.items()},
    )


# HTTP-only (folded into `sources` on the MCP surface).
@router.post("/health-check")
async def source_health_check(
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
) -> HealthCheckResponse:
    """Force a live health check on one source."""
    agg.require_source(name)
    hc = await agg.source_health_check(name)
    return HealthCheckResponse(
        healthy=hc.healthy,
        latency_ms=hc.latency_ms,
        exc_class=hc.exc_class,
        warnings=list(hc.warnings),
    )


# HTTP-only (agents use find_items instead — this is a UI convenience endpoint).
@router.post("/assigned-to-me")
async def find_assigned_to_me(
    agg: _Agg,
    source: Annotated[str | None, Body(None, embed=True)] = None,
    limit: Annotated[int, Body(100, embed=True)] = 100,
    offset: Annotated[int, Body(0, embed=True)] = 0,
) -> ItemsListResponse:
    """Items where assigned_to_me=True (across all sources or one)."""
    if source is not None:
        agg.require_source(source)
    limit = clip_limit(limit)
    offset = clip_offset(offset)
    items = await agg.find_assigned_to_me(source=source)
    return serialize_items_page(items, offset=offset, limit=limit)


# --- MCP-exposed consolidated tools ----------------------------------------


# `sources` returns different response shapes depending on ``detail`` (summary
# → SourcesListResponse, status → SourceStatusResponse, health →
# HealthCheckResponse). The response type stays dict[str, Any] here because
# Veloce's MCP schema generation can't express a discriminated union today —
# but the ACTUAL values returned are always typed pydantic models, so the
# wire shape is still model-controlled.
@router.post(
    "",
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
    agg: _Agg,
    detail: Annotated[str, Body("summary", embed=True)] = "summary",
    name: Annotated[str | None, Body(None, embed=True)] = None,
) -> Any:
    """Consolidated source inspector (list/status/health stay HTTP-only)."""
    if detail == "summary":
        cards = await agg.list_sources()
        return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])
    if not name:
        raise ValidationError(field="name", reason=f"required for detail={detail}")
    agg.require_source(name)
    if detail == "status":
        return serialize_source_status(await agg.source_status(name))
    if detail == "health":
        hc = await agg.source_health_check(name)
        return HealthCheckResponse(
            healthy=hc.healthy,
            latency_ms=hc.latency_ms,
            exc_class=hc.exc_class,
            warnings=list(hc.warnings),
        )
    raise ValidationError(field="detail", reason="must be one of summary|status|health")


@router.post(
    "/sync",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Trigger a sync. Pass source='all' (default) to fan out across every "
        "configured remote source, or a source name to sync just one. Returns "
        "{results: {name -> SyncResult}}. A sync that takes longer than about a second keeps "
        "running in the background and is reported with outcome 'running'; check "
        "sources(detail='status') for progress. Example: sync github → {source: 'github'}."
    ),
)
async def sync(
    request: Request,
    agg: _Agg,
    source: Annotated[str | None, Body(None, embed=True)] = None,
) -> SyncResultsMapResponse:
    """Consolidated sync (sync_all/sync_source stay HTTP-only).

    ``source`` omitted, ``None``, or ``"all"`` fans out across every source;
    a name syncs just that one. (Kept None-tolerant because Veloce does not
    propagate the Body default into the MCP tool schema.)
    """
    # An MCP tool checks scope in its body: a route that declares dependencies runs its handler
    # over MCP without the calling key, so `needs_scope` must not be used on an MCP tool.
    require_scope("admin")
    if source in (None, "", "all"):
        return await sync_all(request, agg)
    assert source is not None  # narrowed by the branch above
    return SyncResultsMapResponse(results={source: await sync_source(request, agg, source)})


@router.get("/sync-rules")
async def api_sync_rules(agg: _Agg) -> dict[str, Any]:
    """How syncing is configured (read-only; changed with NOTESMCP_* settings)."""
    settings = agg.settings
    return {
        "interval_secs": settings.background_sync_interval_secs,
        "background_sync": settings.stdio_background_sync,
        "archive_retention_days": settings.archive_retention_days,
        "env_var": "NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS",
    }


__all__ = ["router"]
