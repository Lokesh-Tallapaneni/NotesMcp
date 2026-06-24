"""Pre-existing dashboard and API routes — extracted from web/app.py.

Import-only module: defines handlers and exposes a single ``register(app)``
function that mounts them on the Veloce app. No behavior changes; this is a
structural split to keep web/app.py focused on assembly.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from veloce import (
    JSONResponse,
    RedirectResponse,
    Request,
    Response,
    StreamingResponse,
    Veloce,
)

from notesmcp.aggregator.service import MAX_SSE_SUBSCRIBERS, AggregatorService
from notesmcp.core.models import DEFAULT_LINK_TYPE, ItemQuery, LinkType
from notesmcp.serialization import serialize_source_card
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.guards import WriteService, require_aggregator, require_source

# List views render this many records per page. Large enough to skim a backlog,
# small enough that a single fetch + Python slice stays cheap.
LIST_PAGE_SIZE = 100


def _paginate(items: list[Any], page: int, page_size: int = LIST_PAGE_SIZE) -> dict[str, Any]:
    """Slice `items` into a page and return template-ready pager metadata."""
    total = len(items)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, total_pages))
    start = (page - 1) * page_size
    end = start + page_size
    return {
        "items": items[start:end],
        "pager": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
            "has_prev": page > 1,
            "has_next": page < total_pages,
            "prev_page": page - 1,
            "next_page": page + 1,
            "start": start + 1 if total else 0,
            "end": min(end, total),
        },
    }


def _page_param(request: Request) -> int:
    """Coerce the ?page= query parameter into a 1-based int; clamp non-positive."""
    raw = request.query_params.get("page", "1")
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 1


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


# Querystring params we allow to round-trip from the description-rewritten URL
# back to the Azure attachment endpoint. Anything else gets stripped to avoid
# reflecting attacker-controlled data into the response.
_AZURE_ATTACHMENT_QS_WHITELIST: frozenset[str] = frozenset({"fileName", "download"})


logger = logging.getLogger(__name__)

# SSE heartbeat cadence — keepalives below typical proxy idle timeouts.
SSE_HEARTBEAT_SECS = 30.0

# Hard cap on webhook POST body size. Real issue/PR events sit well under
# 100 KB; 1 MiB leaves headroom for unusually large payloads while bounding
# the work a single sender can push through HMAC verification.
WEBHOOK_MAX_BODY_BYTES = 1_048_576


def register(app: Veloce) -> None:
    """Mount the dashboard pages and the remaining (non-MCP) API routes on `app`.

    The 10 dual-exposed item/link operations moved to ``notesmcp.operations.*``
    and are now wired by ``notesmcp.registry.mount_all``. This module owns the
    UI views, the form-style link endpoints, the source / webhook / SSE
    routes, and the dashboard-sync action.
    """
    svc: WriteService = app.state.service
    _register_ui_routes(app, svc)


def _register_ui_routes(app: Veloce, svc: WriteService) -> None:
    templates = app.state.templates

    async def _render_list_view(
        request: Request,
        *,
        view_title: str,
        items: list[Any],
        source: str | None,
    ) -> Response:
        """Render the shared list view (`index.html`) with pager + sidebar projects."""
        projects = await svc.list_projects(source=source)
        page = _paginate(items, _page_param(request))
        response: Response = templates.TemplateResponse(
            "index.html",
            {
                "view_title": view_title,
                "projects": projects,
                "active_source": source,
                **page,
            },
        )
        return response

    @app.get("/")
    async def _root() -> RedirectResponse:
        return RedirectResponse("/today", status_code=307)

    @app.get("/today")
    async def _today(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        buckets = await svc.today(source=source)
        items = list(buckets.overdue) + list(buckets.due_today)
        return await _render_list_view(request, view_title="Today", items=items, source=source)

    @app.get("/inbox")
    async def _inbox(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        items = await svc.inbox(source=source)
        return await _render_list_view(
            request, view_title="Inbox", items=list(items), source=source
        )

    @app.get("/project/{project_id}")
    async def _project(request: Request, project_id: str, source: str | None = None):  # type: ignore[no-untyped-def]
        project = await svc.get_project(project_id)  # type: ignore[arg-type]
        items = await svc.find_items(
            ItemQuery(project_id=project_id, limit=10_000),  # type: ignore[arg-type]
            source=source,
        )
        return await _render_list_view(
            request, view_title=project.name, items=list(items), source=source
        )

    @app.get("/tag/{name}")
    async def _tag(request: Request, name: str, source: str | None = None):  # type: ignore[no-untyped-def]
        tags = {t.name: t.id for t in await svc.list_tags()}
        items: list[Any] = []
        if name in tags:
            items = list(
                await svc.find_items(
                    ItemQuery(tag_ids=frozenset([tags[name]]), limit=10_000),
                    source=source,
                )
            )
        return await _render_list_view(
            request, view_title=f"Tag: {name}", items=items, source=source
        )

    @app.get("/search")
    async def _search(request: Request, q: str = "", source: str | None = None):  # type: ignore[no-untyped-def]
        items = await svc.search(q, limit=10_000, source=source) if q else []
        return await _render_list_view(
            request, view_title=f"Search: {q}", items=list(items), source=source
        )

    @app.get("/source/{name}")
    async def _source_page(request: Request, name: str):  # type: ignore[no-untyped-def]
        ds: DashboardService = app.state.dashboard
        view = await ds.build_view(source_filter=name)
        return templates.TemplateResponse(
            "dashboard.html",
            {"view_title": f"Source: {name}", "view": view, "active_source": name},
        )

    @app.get("/item/{item_id}")
    async def _item_page(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        from notesmcp.web.markdown import render_markdown

        view = await svc.get_item(item_id)  # type: ignore[arg-type]
        if isinstance(svc, AggregatorService):
            links = await svc.list_links(item_id)
            raw = await svc.cache.get_item_raw(item_id)
        else:
            links = {"outgoing": [], "incoming": []}
            raw = None
        source = str(raw.get("source") or "local") if raw else "local"
        external_url = str(raw.get("external_url") or "") if raw else ""
        meta: dict[str, Any] = {}
        if raw and raw.get("raw_payload"):
            try:
                parsed = json.loads(str(raw["raw_payload"]))
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                logger.warning("item_raw_payload_invalid_json", extra={"item_id": item_id})
        return templates.TemplateResponse(
            "item.html",
            {
                "item": view.item,
                "project_name": view.project_name,
                "tag_names": view.tag_names,
                "blockers": view.blockers,
                "blocked_by": view.blocked_by,
                "rendered_body": render_markdown(view.item.body),
                "links": links,
                "link_types": list(LinkType),
                "source": source,
                "external_url": external_url,
                "meta": meta,
            },
        )

    @app.post("/api/items/{item_id}/links")
    async def _add_link(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        from notesmcp.operations.links import link_items

        agg = require_aggregator(svc, what="links")
        form = await request.form()
        await link_items(
            agg,
            from_item_id=item_id,
            to_item_id=str(form.get("to_item_id") or "").strip(),
            link_type=str(form.get("link_type") or DEFAULT_LINK_TYPE.value),
        )
        return RedirectResponse(f"/item/{item_id}", status_code=303)

    @app.post("/api/items/{item_id}/links/remove")
    async def _remove_link(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        from notesmcp.operations.links import unlink_items

        agg = require_aggregator(svc, what="links")
        form = await request.form()
        await unlink_items(
            agg,
            from_item_id=item_id,
            to_item_id=str(form.get("to_item_id") or "").strip(),
            link_type=str(form.get("link_type") or DEFAULT_LINK_TYPE.value),
        )
        return RedirectResponse(f"/item/{item_id}", status_code=303)

    @app.get("/dashboard")
    async def _dashboard(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        ds: DashboardService = app.state.dashboard
        view = await ds.build_view(source_filter=source)
        mk_obj = getattr(app.state, "master_key", None)
        return templates.TemplateResponse(
            "dashboard.html",
            {
                "view_title": "Dashboard",
                "view": view,
                "active_source": source,
                "master_key_source": getattr(mk_obj, "source", None),
                "master_key_path": str(getattr(mk_obj, "path", "") or ""),
            },
        )

    def _spawn_bg(coro: Any) -> None:
        task = asyncio.create_task(coro)
        bg: set[asyncio.Task[Any]] = app.state.bg_tasks
        bg.add(task)
        task.add_done_callback(bg.discard)

    @app.post("/api/dashboard/sync")
    async def _dashboard_sync() -> Response:
        # ItemService keeps the not_remote 400 + lock semantics; AggregatorService
        # fans out via sync_all(). Wire format diverges per branch by design.
        if isinstance(svc, AggregatorService):
            _spawn_bg(svc.sync_all())
            return Response(status_code=202)
        ds: DashboardService = app.state.dashboard
        info = await svc.backend_info()
        if not info["is_remote"]:
            return JSONResponse(
                {
                    "code": "not_remote",
                    "message": f"backend {info['backend']} has no remote to sync",
                },
                status_code=400,
            )
        scheduled = ds.schedule_sync()
        return Response(status_code=202 if scheduled else 200)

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
        _spawn_bg(agg.sync_source(name))
        return Response(status_code=202)

    @app.post("/api/sources/sync-all")
    async def _api_sync_all() -> Response:
        agg = require_aggregator(svc, what="sync-all")
        _spawn_bg(agg.sync_all())
        return Response(status_code=202)

    @app.post("/webhooks/{source}")
    async def _webhook_receiver(request: Request, source: str) -> Response:
        """Receive a provider webhook, verify it, schedule a sync, fan out an SSE event."""
        agg = require_aggregator(svc, what="webhooks")
        require_source(agg, source)
        if not agg.is_configured(source):
            return JSONResponse(
                {"code": "source_unconfigured", "message": f"source {source!r} unconfigured"},
                status_code=503,
            )
        # If the provider declares a webhook_secret field, require it at
        # receive time. An unset secret would otherwise leave the endpoint
        # unauthenticated since signature verification short-circuits.
        provider = agg.get_source(source)
        if provider is not None and any(
            f.key == "webhook_secret" for f in provider.CREDENTIAL_SCHEMA.fields
        ):
            secret = await agg.resolve_credential(source, "webhook_secret")
            if not secret:
                return JSONResponse(
                    {
                        "error": "webhook_secret_required",
                        "hint": (
                            f"configure NOTESMCP_{source.upper()}_WEBHOOK_SECRET to enable "
                            "webhook signature verification"
                        ),
                    },
                    status_code=503,
                )
        body = await request.body()
        headers = {k: v for k, v in request.headers.items()}
        result = await agg.handle_webhook_for(source, headers=headers, body=body)
        if not result["accepted"]:
            return JSONResponse(
                {"code": "webhook_rejected", "message": result["detail"]},
                status_code=400,
            )
        if result["triggered_sync"]:
            # TODO replay protection: deduplicate by delivery id before scheduling.
            _spawn_bg(agg.sync_source(source))
            await agg.publish_event(
                {
                    "type": "source_webhook",
                    "source": source,
                    "changed": result["changed_item_ids"],
                }
            )
        return JSONResponse({"ok": True, "detail": result["detail"]})

    @app.get("/api/events")
    async def _api_events(request: Request) -> Response:
        """Server-Sent Events stream for dashboard push notifications."""
        agg = require_aggregator(svc, what="events")
        # Gate at the route boundary so an over-cap client sees a clean 503
        # rather than a 200 followed by a broken stream. The matching check
        # inside `subscribe_events` stays as defence-in-depth for non-HTTP
        # subscribers (MCP tools, tests).
        if agg.event_subscriber_count() >= MAX_SSE_SUBSCRIBERS:
            return JSONResponse(
                {
                    "code": "too_many_subscribers",
                    "message": "sse subscriber cap reached",
                    "max": MAX_SSE_SUBSCRIBERS,
                },
                status_code=503,
            )

        async def _stream() -> Any:
            # `request.is_disconnected()` is dead code in this Veloce build
            # (always returns False). Disconnect is detected by the ASGI
            # server raising on the next yield; the `async with` cleanup then
            # removes the subscriber.
            async with agg.subscribe_events() as queue:
                yield b"event: connected\ndata: {}\n\n"
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=SSE_HEARTBEAT_SECS)
                    except TimeoutError:
                        yield b": keepalive\n\n"
                    else:
                        event_type = str(event.get("type") or "message")
                        payload = json.dumps(event)
                        yield f"event: {event_type}\ndata: {payload}\n\n".encode()

        return StreamingResponse(
            _stream(),
            content_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )


__all__ = ["register"]
