"""Pre-existing dashboard and API routes — extracted from web/app.py.

Import-only module: defines handlers and exposes a single ``register(app)``
function that mounts them on the Veloce app. No behavior changes; this is a
structural split to keep web/app.py focused on assembly.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated, Any

from veloce import (
    Body,
    JSONResponse,
    RedirectResponse,
    Request,
    Response,
    StreamingResponse,
    Veloce,
)

from notesmcp.aggregator.service import MAX_SSE_SUBSCRIBERS, AggregatorService
from notesmcp.core.models import ItemQuery
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import _card_to_dict
from notesmcp.serialization import serialize_item
from notesmcp.web.dashboard import DashboardService

WriteService = ItemService | AggregatorService

logger = logging.getLogger(__name__)

# SSE heartbeat cadence — keepalives below typical proxy idle timeouts.
SSE_HEARTBEAT_SECS = 30.0

# Hard cap on webhook POST body size. Real issue/PR events sit well under
# 100 KB; 1 MiB leaves headroom for unusually large payloads while bounding
# the work a single sender can push through HMAC verification.
WEBHOOK_MAX_BODY_BYTES = 1_048_576


def register(app: Veloce) -> None:
    """Mount all pre-existing dashboard and API routes on `app`."""
    svc: WriteService = app.state.service
    _register_api_routes(app, svc)
    _register_ui_routes(app, svc)


def _register_api_routes(app: Veloce, svc: WriteService) -> None:
    """Attach the seven dual-exposed JSON API routes to `app`.

    Each handler is also discoverable as an MCP tool because the decorators
    carry `expose_as_mcp_tool=True`. Reused by the MCP stdio server so the
    same handlers serve both transports.
    """

    @app.get(
        "/api/items/{item_id}",
        expose_as_mcp_tool=True,
        mcp_description=(
            "Read a single item with expanded relations: project name, tag "
            "names, blocker IDs, and IDs of items this one blocks."
        ),
    )
    async def get_item(item_id: str) -> dict[str, Any]:
        view = await svc.get_item(item_id)  # type: ignore[arg-type]
        return {
            "item": serialize_item(view.item),
            "project_name": view.project_name,
            "tag_names": list(view.tag_names),
            "blockers": list(view.blockers),
            "blocked_by": list(view.blocked_by),
            "id": view.item.id,
            "title": view.item.title,
        }

    @app.post(
        "/api/items",
        expose_as_mcp_tool=True,
        mcp_description=(
            "Capture a new item (note or task). If 'title' is omitted, it is "
            "derived from the first non-empty line of 'body'. Tags are auto-"
            "created by name (lowercased, dash-case). Returns the created item."
        ),
    )
    async def add_item(
        title: Annotated[str | None, Body(None, embed=True)] = None,
        body: Annotated[str | None, Body(None, embed=True)] = None,
        project_id: Annotated[str | None, Body(None, embed=True)] = None,
        tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
        is_task: Annotated[bool | None, Body(False, embed=True)] = False,
    ) -> dict[str, Any]:
        # Veloce passes None when the MCP/HTTP client omits the field;
        # coerce so the service sees the documented default.
        item = await svc.add_item(
            title=title,
            body=body,
            project_id=project_id,  # type: ignore[arg-type]
            tags=list(tags or ()),
            is_task=bool(is_task),
        )
        return serialize_item(item)

    @app.post(
        "/api/items/{item_id}/done",
        expose_as_mcp_tool=True,
        mcp_description=(
            "Mark a task done. Refuses if the item is a note (not a task) or "
            "has unresolved blocker dependencies. Pass force=true to override "
            "blockers."
        ),
    )
    async def mark_done(
        item_id: str,
        force: Annotated[bool | None, Body(False, embed=True)] = False,
    ) -> dict[str, Any]:
        return serialize_item(await svc.mark_done(item_id, force=bool(force)))  # type: ignore[arg-type]

    @app.post(
        "/api/items/{item_id}/undone",
        expose_as_mcp_tool=True,
        mcp_description="Re-open a previously completed task.",
    )
    async def mark_undone(item_id: str) -> dict[str, Any]:
        return serialize_item(await svc.mark_undone(item_id))  # type: ignore[arg-type]

    @app.post(
        "/api/items/{item_id}/snooze",
        expose_as_mcp_tool=True,
        mcp_description=(
            "Hide item from default reads until a future time. 'until' accepts "
            "ISO 8601 (e.g. 2026-05-18T09:00:00+00:00) or natural language "
            "(e.g. 'tomorrow 9am')."
        ),
    )
    async def snooze(
        item_id: str,
        until: Annotated[str, Body(embed=True)],
    ) -> dict[str, Any]:
        from notesmcp.mcp_server.dates import parse_when

        when = parse_when(until)
        assert when is not None
        return serialize_item(await svc.snooze(item_id, when))  # type: ignore[arg-type]

    @app.patch(
        "/api/items/{item_id}/body",
        expose_as_mcp_tool=True,
        mcp_description=("Replace an item's markdown body in one call. Use for note-style edits."),
    )
    async def set_body(
        item_id: str,
        body: Annotated[str, Body(embed=True)],
    ) -> dict[str, Any]:
        return serialize_item(await svc.set_body(item_id, body))  # type: ignore[arg-type]

    @app.post(
        "/api/items/{item_id}/archive",
        expose_as_mcp_tool=True,
        mcp_description=(
            "Soft-delete (archive) an item. Hidden from default reads; visible "
            "with include_archived=true."
        ),
    )
    async def archive_item(item_id: str) -> dict[str, Any]:
        await svc.archive_item(item_id)  # type: ignore[arg-type]
        return {"ok": True}

    @app.post(
        "/api/links",
        expose_as_mcp_tool=True,
        mcp_description=(
            "Link two items together so they show up as related on each other's pages. "
            "Use when a Notion design, a GitHub PR, and a Todoist task are about the same "
            "piece of work. link_type is one of related_to, implements, references, "
            "duplicates. Self-links are rejected; duplicate triples are idempotent."
        ),
    )
    async def link_items(
        from_item_id: Annotated[str, Body(embed=True)],
        to_item_id: Annotated[str, Body(embed=True)],
        link_type: Annotated[str | None, Body("related_to", embed=True)] = "related_to",
    ) -> dict[str, Any]:
        kind = link_type or "related_to"
        agg = _require_aggregator(svc, "link_items")
        await agg.link_items(
            from_item_id=from_item_id,
            to_item_id=to_item_id,
            link_type=kind,  # type: ignore[arg-type]
        )
        return {
            "ok": True,
            "from_item_id": from_item_id,
            "to_item_id": to_item_id,
            "link_type": kind,
        }

    @app.post(
        "/api/links/remove",
        expose_as_mcp_tool=True,
        mcp_description=(
            "Remove a previously-recorded link between two items. Returns "
            "{ok, removed} — removed=false means no matching link existed."
        ),
    )
    async def unlink_items(
        from_item_id: Annotated[str, Body(embed=True)],
        to_item_id: Annotated[str, Body(embed=True)],
        link_type: Annotated[str, Body(embed=True)],
    ) -> dict[str, Any]:
        agg = _require_aggregator(svc, "unlink_items")
        removed = await agg.unlink_items(
            from_item_id=from_item_id,
            to_item_id=to_item_id,
            link_type=link_type,  # type: ignore[arg-type]
        )
        return {"ok": True, "removed": removed}

    @app.get(
        "/api/items/{item_id}/links",
        expose_as_mcp_tool=True,
        mcp_description=(
            "List all links touching this item. Returns {outgoing, incoming} where each "
            "entry carries {item_id, link_type, created_at, item_title, item_source}."
        ),
    )
    async def list_links(item_id: str) -> dict[str, Any]:
        agg = _require_aggregator(svc, "list_links")
        return await agg.list_links(item_id)


def _require_aggregator(svc: WriteService, tool: str) -> AggregatorService:
    from notesmcp.core.errors import AdapterError

    if not isinstance(svc, AggregatorService):
        raise AdapterError(backend="multi", message=f"{tool} requires multi-source aggregator")
    return svc


def _register_ui_routes(app: Veloce, svc: WriteService) -> None:
    templates = app.state.templates

    @app.get("/")
    async def _root() -> RedirectResponse:
        return RedirectResponse("/today", status_code=307)

    def _agg(source: str | None) -> AggregatorService | None:
        return svc if (source and isinstance(svc, AggregatorService)) else None

    @app.get("/today")
    async def _today(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        agg = _agg(source)
        if agg is not None:
            buckets = await agg.today(source=source)
            projects = await agg.list_projects(source=source)
        else:
            buckets = await svc.today()
            projects = await svc.list_projects()
        return templates.TemplateResponse(
            "index.html",
            {
                "view_title": "Today",
                "items": list(buckets.overdue) + list(buckets.due_today),
                "projects": projects,
                "active_source": source,
            },
        )

    @app.get("/inbox")
    async def _inbox(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        agg = _agg(source)
        if agg is not None:
            items = await agg.inbox(source=source)
            projects = await agg.list_projects(source=source)
        else:
            items = await svc.inbox()
            projects = await svc.list_projects()
        return templates.TemplateResponse(
            "index.html",
            {
                "view_title": "Inbox",
                "items": items,
                "projects": projects,
                "active_source": source,
            },
        )

    @app.get("/project/{project_id}")
    async def _project(request: Request, project_id: str, source: str | None = None):  # type: ignore[no-untyped-def]
        agg = _agg(source)
        project = await svc.get_project(project_id)  # type: ignore[arg-type]
        if agg is not None:
            items = await agg.find_items(ItemQuery(project_id=project_id), source=source)  # type: ignore[arg-type]
            projects = await agg.list_projects(source=source)
        else:
            items = await svc.find_items(ItemQuery(project_id=project_id))  # type: ignore[arg-type]
            projects = await svc.list_projects()
        return templates.TemplateResponse(
            "index.html",
            {
                "view_title": project.name,
                "items": items,
                "projects": projects,
                "active_source": source,
            },
        )

    @app.get("/tag/{name}")
    async def _tag(request: Request, name: str, source: str | None = None):  # type: ignore[no-untyped-def]
        agg = _agg(source)
        tags = {t.name: t.id for t in await svc.list_tags()}
        items = []
        if name in tags:
            q = ItemQuery(tag_ids=frozenset([tags[name]]))
            if agg is not None:
                items = await agg.find_items(q, source=source)
            else:
                items = await svc.find_items(q)
        projects = (
            await agg.list_projects(source=source) if agg is not None else await svc.list_projects()
        )
        return templates.TemplateResponse(
            "index.html",
            {
                "view_title": f"Tag: {name}",
                "items": items,
                "projects": projects,
                "active_source": source,
            },
        )

    @app.get("/search")
    async def _search(request: Request, q: str = "", source: str | None = None):  # type: ignore[no-untyped-def]
        agg = _agg(source)
        if q:
            items = await agg.search(q, source=source) if agg is not None else await svc.search(q)
        else:
            items = []
        projects = (
            await agg.list_projects(source=source) if agg is not None else await svc.list_projects()
        )
        return templates.TemplateResponse(
            "index.html",
            {
                "view_title": f"Search: {q}",
                "items": items,
                "projects": projects,
                "active_source": source,
            },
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
        else:
            links = {"outgoing": [], "incoming": []}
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
            },
        )

    @app.post("/api/items/{item_id}/links")
    async def _add_link(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        if not isinstance(svc, AggregatorService):
            return JSONResponse(
                {"code": "not_aggregator", "message": "service is not AggregatorService"},
                status_code=400,
            )
        form = await request.form()
        to_item_id = str(form.get("to_item_id") or "").strip()
        link_type = str(form.get("link_type") or "related_to")
        await svc.link_items(
            from_item_id=item_id,
            to_item_id=to_item_id,
            link_type=link_type,  # type: ignore[arg-type]
        )
        return RedirectResponse(f"/item/{item_id}", status_code=303)

    @app.post("/api/items/{item_id}/links/remove")
    async def _remove_link(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        if not isinstance(svc, AggregatorService):
            return JSONResponse(
                {"code": "not_aggregator", "message": "service is not AggregatorService"},
                status_code=400,
            )
        form = await request.form()
        to_item_id = str(form.get("to_item_id") or "").strip()
        link_type = str(form.get("link_type") or "related_to")
        await svc.unlink_items(
            from_item_id=item_id,
            to_item_id=to_item_id,
            link_type=link_type,  # type: ignore[arg-type]
        )
        return RedirectResponse(f"/item/{item_id}", status_code=303)

    @app.get("/dashboard")
    async def _dashboard(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        ds: DashboardService = app.state.dashboard
        view = await ds.build_view(source_filter=source)
        return templates.TemplateResponse(
            "dashboard.html",
            {"view_title": "Dashboard", "view": view, "active_source": source},
        )

    def _spawn_bg(coro: Any) -> None:
        task = asyncio.create_task(coro)
        bg: set[asyncio.Task[Any]] = app.state.bg_tasks
        bg.add(task)
        task.add_done_callback(bg.discard)

    @app.post("/api/dashboard/sync")
    async def _dashboard_sync() -> Response:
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
        if not isinstance(svc, AggregatorService):
            return JSONResponse(
                {"code": "not_aggregator", "message": "service is not AggregatorService"},
                status_code=400,
            )
        cards = await svc.list_sources()
        return JSONResponse({"sources": [_card_to_dict(c) for c in cards]})

    @app.post("/api/sources/{name}/sync")
    async def _api_sync_source(name: str) -> Response:
        if not isinstance(svc, AggregatorService):
            return JSONResponse(
                {"code": "not_aggregator", "message": "service is not AggregatorService"},
                status_code=400,
            )
        if not svc.has_source(name):
            return JSONResponse(
                {"code": "unknown_source", "message": f"no source named {name!r}"},
                status_code=404,
            )
        _spawn_bg(svc.sync_source(name))
        return Response(status_code=202)

    @app.post("/api/sources/sync-all")
    async def _api_sync_all() -> Response:
        if not isinstance(svc, AggregatorService):
            return JSONResponse(
                {"code": "not_aggregator", "message": "service is not AggregatorService"},
                status_code=400,
            )
        _spawn_bg(svc.sync_all())
        return Response(status_code=202)

    @app.post("/webhooks/{source}")
    async def _webhook_receiver(request: Request, source: str) -> Response:
        """Receive a provider webhook, verify it, schedule a sync, fan out an SSE event."""
        if not isinstance(svc, AggregatorService):
            return JSONResponse(
                {"code": "not_aggregator", "message": "webhooks require aggregator"},
                status_code=400,
            )
        if not svc.has_source(source):
            return JSONResponse(
                {"code": "unknown_source", "message": f"no source named {source!r}"},
                status_code=404,
            )
        if not svc.is_configured(source):
            return JSONResponse(
                {"code": "source_unconfigured", "message": f"source {source!r} unconfigured"},
                status_code=503,
            )
        # If the provider declares a webhook_secret field, require it at
        # receive time. An unset secret would otherwise leave the endpoint
        # unauthenticated since signature verification short-circuits.
        provider = svc.get_source(source)
        if provider is not None and any(
            f.key == "webhook_secret" for f in provider.CREDENTIAL_SCHEMA.fields
        ):
            secret = await svc.resolve_credential(source, "webhook_secret")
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
        result = await svc.handle_webhook_for(source, headers=headers, body=body)
        if not result["accepted"]:
            return JSONResponse(
                {"code": "webhook_rejected", "message": result["detail"]},
                status_code=400,
            )
        if result["triggered_sync"]:
            # TODO replay protection: deduplicate by delivery id before scheduling.
            _spawn_bg(svc.sync_source(source))
            await svc.publish_event(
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
        if not isinstance(svc, AggregatorService):
            return JSONResponse(
                {"code": "not_aggregator", "message": "events require aggregator"},
                status_code=400,
            )
        agg = svc
        # Gate at the route boundary so an over-cap client sees a clean 503
        # rather than a 200 followed by a broken stream. The matching check
        # inside `subscribe_events` stays as defence-in-depth for non-HTTP
        # subscribers (MCP tools, tests).
        if len(agg._event_subscribers) >= MAX_SSE_SUBSCRIBERS:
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
