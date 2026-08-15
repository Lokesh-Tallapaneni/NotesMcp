"""Source-management HTTP surface — listing, per-source sync, Azure attachment proxy."""

from __future__ import annotations

import logging
import re

from veloce import JSONResponse, Request, Response, Veloce

from notesmcp.operations.serialization import serialize_source_card
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.guards import WriteService, require_aggregator, require_source
from notesmcp.web.routes.events import _spawn_bg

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


def register(app: Veloce) -> None:
    """Mount the source-management endpoints on ``app``."""
    svc: WriteService = app.state.service

    @app.get("/api/backend/status")
    async def _api_backend_status() -> Response:
        """Compact sync-status feed for the header icon on every page.

        Returns:
          state: 'ok' | 'syncing' | 'stale' | 'error' | 'local'
          label: short human string ("Local · no sync needed", "Stale",
                 "Check failed · KeyError", "Synced 3m ago")
          detail: longer label for the tooltip
        """
        ds: DashboardService = app.state.dashboard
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
            label = (
                f"Synced {bk.last_sync_age_label} ago" if bk.last_sync_age_label else "Synced"
            )
        return JSONResponse(
            {
                "state": state,
                "label": label,
                "detail": bk.identity_label or bk.backend,
                "last_sync_age": bk.last_sync_age_label,
            }
        )

    @app.get("/api/sources")
    async def _api_list_sources() -> Response:
        agg = require_aggregator(svc, what="sources listing")
        cards = await agg.list_sources()
        return JSONResponse({"sources": [serialize_source_card(c) for c in cards]})

    @app.get("/api/sources/azure/attachment/{attachment_id}")
    async def _azure_attachment(request: Request, attachment_id: str) -> Response:
        """Stream an Azure DevOps work-item attachment with the configured PAT.

        Embedded ``<img>`` tags in Azure descriptions get rewritten to this
        path at ingestion. We re-issue the request with auth so the browser
        can render images that would otherwise 401.
        """
        from notesmcp.sources.azure import AzureSource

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
        # browsers won't render in <img>. Sniff the well-known image magic
        # bytes so embedded screenshots render inline; fall back to whatever
        # Azure said. SVG is intentionally NOT sniffed — same-origin SVG with
        # inline <script> is an XSS vector for any user who can write a work
        # item description.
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

    @app.post("/api/sources/{name}/sync")
    async def _api_sync_source(name: str) -> Response:
        agg = require_aggregator(svc, what="source sync")
        require_source(agg, name)
        _spawn_bg(app, agg.sync_source(name))
        return Response(status_code=202)

    @app.post("/api/sources/sync-all")
    async def _api_sync_all() -> Response:
        agg = require_aggregator(svc, what="sync-all")
        _spawn_bg(app, agg.sync_all())
        return Response(status_code=202)


__all__ = ["_AZURE_ATTACHMENT_QS_WHITELIST", "_sniff_image_type", "register"]
