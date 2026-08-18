"""Source management surface — listing, sync, health, and the Azure attachment proxy.

Two coexisting shapes:

* GET/POST convenience routes for the browser and legacy scripts
  (``/api/sources``, ``/api/list-sources``, ``/api/source-status``,
  ``/api/sync-source``, ``/api/sync-all``, ``/api/source-health-check``,
  ``/api/find-assigned-to-me``, plus ``/api/backend/status`` for the header
  icon and ``/api/sources/azure/attachment/{id}`` for embedded images).
* Two MCP-exposed tools (``sources`` and ``sync``) that fold the read/health
  helpers and the sync fan-out into single tools the LLM can call.

Per-backend synchronous ``/api/sources/{name}/sync`` + ``/sync-status`` live
in ``web/routes/backends.py`` — one place per concrete backend so a grep for
``/api/sources/github/sync`` finds the code that answers it. The old
parametric ``/api/sources/{name}/sync`` (fire-and-forget 202) was retired to
resolve the duplicate-route registration (audit C2).

``/api/sources/sync-all`` stays here — it fan-outs via the background
semaphore and there is no per-backend equivalent.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated, Any

from veloce import APIRouter, Body, JSONResponse, Request, Response

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.operations.serialization import (
    serialize_item,
    serialize_source_card,
    serialize_source_status,
    serialize_sync_result,
)
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.guards import WriteService, require_aggregator, require_source
from notesmcp.web.pagination import clip_limit
from notesmcp.web.routes.events import _spawn_bg
from notesmcp.web.schemas import (
    BackendStatusResponse,
    ErrorResponse,
    HealthCheckResponse,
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
_AZURE_ATTACHMENT_QS_WHITELIST: frozenset[str] = frozenset({"fileName", "download"})


def _sniff_image_type(data: bytes) -> str | None:
    """Return an image/* content-type for known magic bytes; None otherwise.

    Deliberately omits SVG. SVG payloads served same-origin are an XSS vector
    (inline ``<script>`` runs when the URL is opened directly or embedded via
    ``<object>``), and any Azure-write-capable user can upload one. Treat
    unrecognised payloads as ``application/octet-stream``.
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


router = APIRouter(tags=["sources"])


# --- Browser / dashboard helpers -------------------------------------------


@router.get("/api/backend/status")
async def api_backend_status(request: Request) -> BackendStatusResponse:
    """Compact sync-status feed for the header icon on every page."""
    ds: DashboardService = request.app.state.dashboard
    view = await ds.build_view(source_filter=None)
    bk = view.backend
    if bk.error_class:
        state, label = "error", f"Check failed · {bk.error_class}"
    elif not bk.is_remote:
        state, label = "local", "Local · no sync needed"
    elif bk.syncing:
        state, label = "syncing", "Syncing"
    elif bk.is_stale:
        state, label = "stale", "Stale · data is old"
    else:
        state = "ok"
        label = f"Synced {bk.last_sync_age_label} ago" if bk.last_sync_age_label else "Synced"
    return BackendStatusResponse(
        state=state,
        label=label,
        detail=bk.identity_label or bk.backend,
        last_sync_age=bk.last_sync_age_label,
    )


@router.get("/api/sources")
async def api_list_sources(request: Request) -> SourcesListResponse:
    """Return per-source dashboard cards (aggregator-only; HTTP-only)."""
    svc: WriteService = request.app.state.service
    agg = require_aggregator(svc, what="sources listing")
    cards = await agg.list_sources()
    return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])


@router.get(
    "/api/sources/azure/attachment/{attachment_id}",
    responses={
        400: {"model": ErrorResponse, "description": "attachment_id not a UUID"},
        502: {"model": ErrorResponse, "description": "upstream Azure fetch failed"},
        503: {"model": ErrorResponse, "description": "azure source not configured"},
    },
)
async def azure_attachment(request: Request, attachment_id: str) -> Response:
    """Stream an Azure DevOps work-item attachment with the configured PAT.

    Embedded ``<img>`` tags in Azure descriptions get rewritten to this path
    at ingestion. We re-issue the request with auth so the browser can
    render images that would otherwise 401.
    """
    from notesmcp.sources.azure import AzureSource

    svc: WriteService = request.app.state.service
    agg = require_aggregator(svc, what="azure attachment")
    require_source(agg, "azure")
    # Lightweight GUID validation — Azure attachment IDs are UUIDs.
    if not re.fullmatch(
        r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}",
        attachment_id,
    ):
        return JSONResponse(
            {"code": "invalid_attachment_id", "message": "expected a UUID"},
            status_code=400,
        )
    source = agg.get_source("azure")
    if not isinstance(source, AzureSource):
        return JSONResponse(
            {"code": "azure_unconfigured", "message": "azure source not configured"},
            status_code=503,
        )
    try:
        content, _content_type = await source.fetch_attachment(attachment_id)
    except Exception:
        logger.exception("azure_attachment_fetch_failed")
        return JSONResponse(
            {"code": "attachment_fetch_failed", "message": "upstream fetch failed"},
            status_code=502,
        )
    # Azure returns `application/octet-stream` for most downloads, which
    # browsers won't render in <img>. Sniff the well-known image magic bytes
    # so embedded screenshots render inline; fall back to whatever Azure
    # said. SVG is intentionally NOT sniffed — same-origin SVG with inline
    # <script> is an XSS vector for any user who can write a work item.
    resolved_type = _sniff_image_type(content) or "application/octet-stream"
    # Defense-in-depth headers. CSP `sandbox` neutralises any script that
    # somehow sneaks through (e.g. an SVG that bypasses sniffing because
    # Azure mislabeled it); X-Content-Type-Options stops the browser from
    # re-sniffing into something more permissive. `private` cache scope
    # because the bytes are tied to the configured PAT.
    return Response(
        body=content,
        content_type=resolved_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/api/sources/sync-all")
async def api_sync_all(request: Request) -> Response:
    """Fan-out sync across every source, fire-and-forget (returns 202).

    No response body → no pydantic model.
    """
    svc: WriteService = request.app.state.service
    agg = require_aggregator(svc, what="sync-all")
    _spawn_bg(request.app, agg.sync_all())
    return Response(status_code=202)


# --- Aggregator read/health helpers (HTTP-only) ----------------------------


# HTTP-only (folded into `sources` on the MCP surface).
@router.post("/api/list-sources")
async def list_sources(request: Request) -> SourcesListResponse:
    """List configured sources with identity, item totals, last sync, and health."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="list_sources")
    cards = await svc.list_sources()
    return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])


# HTTP-only (folded into `sources` on the MCP surface).
@router.post("/api/source-status")
async def source_status(
    request: Request,
    name: Annotated[str, Body(embed=True)],
) -> SourceStatusResponse:
    """Per-source diagnostic snapshot. No API call."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="source_status")
    svc.require_source(name)
    status = await svc.source_status(name)
    return serialize_source_status(status)


# HTTP-only (folded into `sync` on the MCP surface).
@router.post("/api/sync-source")
async def sync_source(
    request: Request,
    name: Annotated[str, Body(embed=True)],
) -> SyncResultResponse:
    """Manually trigger a sync for one source (synchronous — awaits completion)."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="sync_source")
    svc.require_source(name)
    result = await svc.sync_source(name)
    return serialize_sync_result(result)


# HTTP-only (folded into `sync` on the MCP surface).
@router.post("/api/sync-all")
async def sync_all(request: Request) -> SyncResultsMapResponse:
    """Fan-out sync across every configured remote source (synchronous)."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="sync_all")
    results = await svc.sync_all()
    return SyncResultsMapResponse(
        results={n: serialize_sync_result(r) for n, r in results.items()},
    )


# HTTP-only (folded into `sources` on the MCP surface).
@router.post("/api/source-health-check")
async def source_health_check(
    request: Request,
    name: Annotated[str, Body(embed=True)],
) -> HealthCheckResponse:
    """Force a live health check on one source."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="source_health_check"
    )
    svc.require_source(name)
    hc = await svc.source_health_check(name)
    return HealthCheckResponse(healthy=hc.healthy, latency_ms=hc.latency_ms, exc_class=hc.exc_class)


# HTTP-only (agents use find_items instead — this is a UI convenience endpoint).
@router.post("/api/find-assigned-to-me")
async def find_assigned_to_me(
    request: Request,
    source: Annotated[str | None, Body(None, embed=True)] = None,
    limit: Annotated[int, Body(100, embed=True)] = 100,
    offset: Annotated[int, Body(0, embed=True)] = 0,
) -> ItemsListResponse:
    """Items where assigned_to_me=True (across all sources or one)."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="find_assigned_to_me"
    )
    if source is not None:
        svc.require_source(source)
    limit = clip_limit(limit)
    items = await svc.find_assigned_to_me(source=source)
    window = items[offset : offset + limit]
    truncated = len(items) > offset + limit
    return ItemsListResponse(
        items=[serialize_item(i) for i in window],
        truncated=truncated,
        total=len(items),
        next_offset=(offset + len(window)) if truncated else None,
    )


# --- MCP-exposed consolidated tools ----------------------------------------


# `sources` returns different response shapes depending on ``detail`` (summary
# → SourcesListResponse, status → SourceStatusResponse, health →
# HealthCheckResponse). The response type stays dict[str, Any] here because
# Veloce's MCP schema generation can't express a discriminated union today —
# but the ACTUAL values returned are always typed pydantic models, so the
# wire shape is still model-controlled.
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
    detail: Annotated[str, Body("summary", embed=True)] = "summary",
    name: Annotated[str | None, Body(None, embed=True)] = None,
) -> Any:
    """Consolidated source inspector (list/status/health stay HTTP-only)."""
    svc: AggregatorService = require_aggregator(request.app.state.service, what="sources")
    if detail == "summary":
        cards = await svc.list_sources()
        return SourcesListResponse(sources=[serialize_source_card(c) for c in cards])
    if not name:
        raise ValidationError(field="name", reason=f"required for detail={detail}")
    svc.require_source(name)
    if detail == "status":
        return serialize_source_status(await svc.source_status(name))
    if detail == "health":
        hc = await svc.source_health_check(name)
        return HealthCheckResponse(
            healthy=hc.healthy, latency_ms=hc.latency_ms, exc_class=hc.exc_class
        )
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
) -> SyncResultsMapResponse:
    """Consolidated sync (sync_all/sync_source stay HTTP-only).

    ``source`` omitted, ``None``, or ``"all"`` fans out across every source;
    a name syncs just that one. (Kept None-tolerant because Veloce does not
    propagate the Body default into the MCP tool schema.)
    """
    svc: AggregatorService = require_aggregator(request.app.state.service, what="sync")
    if source in (None, "", "all"):
        results = await svc.sync_all()
        return SyncResultsMapResponse(
            results={n: serialize_sync_result(r) for n, r in results.items()},
        )
    assert source is not None  # narrowed by the branch above
    svc.require_source(source)
    result = await svc.sync_source(source)
    return SyncResultsMapResponse(
        results={source: serialize_sync_result(result)},
    )


__all__ = ["_AZURE_ATTACHMENT_QS_WHITELIST", "_sniff_image_type", "router"]
