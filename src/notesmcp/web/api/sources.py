"""Source management surface: one read, one sync, and the remote attachment proxy.

* ``GET /api/v1/sources`` is the one read (an MCP tool too): ``detail`` is summary (the list),
  status (one source's snapshot) or health (a live ping of one source); status and health need
  ``name``.
* ``POST /api/v1/sources/sync`` is the one sync (an MCP tool too): an optional ``source``
  (omitted or "all" syncs every source) and a ``wait`` flag.
* ``/api/v1/sources/{name}/attachment/{id}`` serves a provider's attachment (embedded Azure
  images); ``/api/v1/sources/azure/attachment/{id}`` is kept as its alias.

Per-backend synchronous ``/api/v1/sources/{name}/sync`` + ``/sync-status`` live in
``web/api/backends.py``: one place per concrete backend, so a grep for
``/api/v1/sources/github/sync`` finds the code that answers it.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from typing import Annotated, Any

from veloce import APIRouter, Body, Depends, JSONResponse, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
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
    mcp_description=(
        "Server health: database, each source's state, sources missing credentials, and "
        "instance_id (the same value means the same server)."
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


_ATTACHMENT_REFUSALS = (
    service.InvalidAttachmentId,
    service.AttachmentsUnsupported,
    service.AttachmentSourceUnconfigured,
    service.AttachmentFetchFailed,
)


async def _attachment_response(
    agg: AggregatorService, name: str, attachment_id: str, *, unconfigured_code: str | None = None
) -> Response:
    try:
        content, content_type = await service.fetch_attachment(agg, name, attachment_id)
    except _ATTACHMENT_REFUSALS as refused:
        code = refused.code
        if unconfigured_code and isinstance(refused, service.AttachmentSourceUnconfigured):
            code = unconfigured_code
        # These routes' error bodies have never carried ``details``.
        return JSONResponse({"code": code, "message": str(refused)}, status_code=refused.status)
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
    "/azure/attachment/{attachment_id}",
    responses={
        400: {"model": ErrorResponse, "description": "attachment_id not a UUID"},
        502: {"model": ErrorResponse, "description": "upstream Azure fetch failed"},
        503: {"model": ErrorResponse, "description": "azure source not configured"},
    },
)
async def azure_attachment(agg: _Agg, attachment_id: str) -> Response:
    """Stream an Azure DevOps work-item attachment (alias of the per-source route).

    Embedded ``<img>`` tags in Azure descriptions get rewritten to this path at ingestion; the
    request is re-issued with auth so the browser can render images that would otherwise 401.
    """
    return await _attachment_response(
        agg, "azure", attachment_id, unconfigured_code=service.AzureUnconfigured.code
    )


@router.get(
    "/{name}/attachment/{attachment_id}",
    responses={
        400: {"model": ErrorResponse, "description": "not an attachment id the source issues"},
        404: {"model": ErrorResponse, "description": "the source has no attachments to fetch"},
        502: {"model": ErrorResponse, "description": "upstream fetch failed"},
        503: {"model": ErrorResponse, "description": "the source is not configured"},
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
# Veloce's MCP schema generation can't express a discriminated union today —
# but the ACTUAL values returned are always typed pydantic models, so the
# wire shape is still model-controlled.
@router.get(
    "",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Configured sources. detail=summary (default): every source with counts, last sync "
        "age and state (ok, stale, failing, never_synced, not_configured). detail=status: "
        "one source's snapshot (needs name, no API call). detail=health: a live API ping "
        "(needs name and an admin key)."
    ),
)
async def sources(
    agg: _Agg,
    detail: str = "summary",
    name: str | None = None,
) -> SourcesListResponse | SourceStatusResponse | HealthCheckResponse:
    """The one source read: the list, one source's status, or a live health ping."""
    if detail == "summary":
        cards = await agg.list_sources()
        return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])
    if not name:
        raise ValidationError(field="name", reason=f"required for detail={detail}")
    agg.require_source(name)
    if detail == "status":
        return serialize_source_status(await agg.source_status(name))
    if detail == "health":
        # A live provider ping behind a GET: the same bar as sync (checked here, not as a route
        # dependency, so MCP callers are covered too).
        require_scope("admin")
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
    mcp_annotations={"openWorldHint": True},
    mcp_description=(
        "Sync every remote source (default) or the one named. A sync longer than about a "
        "second continues in the background with outcome 'running' (wait=false returns that "
        "at once); follow it with sources(detail='status')."
    ),
)
async def sync(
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
