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
in ``web/api/v1/backends.py`` — one place per concrete backend so a grep for
``/api/v1/sources/github/sync`` finds the code that answers it. The old
parametric ``/api/v1/sources/{name}/sync`` (fire-and-forget 202) was retired to
resolve the duplicate-route registration (audit C2).

``/api/v1/sources/sync-all`` stays here — it fan-outs via the background
semaphore and there is no per-backend equivalent.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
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
from notesmcp.web.api.events import _spawn_bg
from notesmcp.web.dates import format_relative_time
from notesmcp.web.deps import get_aggregator
from notesmcp.web.pagination import clip_limit, clip_offset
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


router = APIRouter(prefix="/sources", tags=["sources"])
health_router = APIRouter(prefix="/health", tags=["sources"])
routers = (router, health_router)


_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


# --- Browser / dashboard helpers -------------------------------------------


def _age_label(secs: int | None) -> str | None:
    if secs is None:
        return None
    return format_relative_time(datetime.now(UTC) - timedelta(seconds=secs))


async def backend_status(service: Any) -> BackendStatusResponse:
    """Header-icon state from the source cards alone: no dashboard build, no item queries."""
    if not isinstance(service, AggregatorService):
        return BackendStatusResponse(
            state="local", label="Local · no sync needed", detail="local", last_sync_age=None
        )
    cards = [c for c in await service.list_sources() if c.is_remote]
    unconfigured = [c for c in cards if c.unconfigured]
    live = [c for c in cards if not c.unconfigured]
    ages = [c.last_sync_age_secs for c in live if c.last_sync_age_secs is not None]
    age = _age_label(min(ages)) if ages else None
    setup = f"{len(unconfigured)} source{'s' if len(unconfigured) != 1 else ''} need setup"
    failing = [c for c in live if c.health == "red"]
    if failing:
        state, label = "error", f"{len(failing)} source{'s' if len(failing) != 1 else ''} failing"
    elif any(c.health == "amber" for c in live):
        state, label = "stale", "Stale · data is old"
    elif live:
        state = "ok"
        label = f"Synced {age} ago" if age else "Synced"
        if unconfigured:
            label += f" · {setup}"
    elif unconfigured:
        state, label = "setup", setup
    else:
        state, label = "local", "Local · no sync needed"
    detail = ", ".join(c.name for c in live) or "local"
    return BackendStatusResponse(state=state, label=label, detail=detail, last_sync_age=age)


@health_router.get(
    "",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Server health in one call: database reachable, each source's state (ok, stale, "
        "failing, not_configured) and which sources still need credentials."
    ),
)
async def health(agg: _Agg) -> HealthResponse:
    """Database and per-source health."""
    async with agg.cache.connect() as conn:
        await conn.execute("SELECT 1")
    states: dict[str, str] = {}
    for card in await agg.list_sources():
        if not card.is_remote:
            continue
        if card.unconfigured:
            states[card.name] = "not_configured"
        else:
            states[card.name] = {"red": "failing", "amber": "stale"}.get(card.health, "ok")
    bad = any(s in {"failing", "stale"} for s in states.values())
    return HealthResponse(
        status="degraded" if bad else "ready",
        database="ok",
        sources=states,
        not_configured=sorted(n for n, s in states.items() if s == "not_configured"),
    )


@router.get("/backend-status")
async def api_backend_status(request: Request) -> BackendStatusResponse:
    """Compact sync-status feed for the header icon on every page."""
    return await backend_status(request.app.state.service)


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

    Embedded ``<img>`` tags in Azure descriptions get rewritten to this path
    at ingestion. We re-issue the request with auth so the browser can
    render images that would otherwise 401.
    """
    from notesmcp.sources.azure import AzureSource

    agg.require_source("azure")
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


@router.post("/sync-all")
async def api_sync_all(request: Request, agg: _Agg) -> Response:
    """Fan-out sync across every source, fire-and-forget (returns 202).

    No response body → no pydantic model.
    """
    require_scope("admin")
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
@router.post("/sync-source")
async def sync_source(
    request: Request,
    agg: _Agg,
    name: Annotated[str, Body(embed=True)],
) -> SyncResultResponse:
    """Start a sync for one source; returns its result if quick, else outcome ``running``."""
    require_scope("admin")
    agg.require_source(name)
    task = _spawn_bg(request.app, agg.sync_source(name))
    result = await _await_briefly(task, SYNC_INLINE_WAIT_SECS)
    return _RUNNING if result is None else serialize_sync_result(result)


# HTTP-only (folded into `sync` on the MCP surface).
@router.post("/sync-all/wait")
async def sync_all(request: Request, agg: _Agg) -> SyncResultsMapResponse:
    """Fan-out sync across every configured remote source; slow syncs finish in the background."""
    require_scope("admin")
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
    return HealthCheckResponse(healthy=hc.healthy, latency_ms=hc.latency_ms, exc_class=hc.exc_class)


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
            healthy=hc.healthy, latency_ms=hc.latency_ms, exc_class=hc.exc_class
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


__all__ = ["_sniff_image_type", "router"]
