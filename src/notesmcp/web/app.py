from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from veloce import (
    Body,
    Jinja2Templates,
    JSONResponse,
    Request,
    Response,
    Veloce,
)

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.logging_setup import configure_logging
from notesmcp.mcp_server.tools import _card_to_dict
from notesmcp.serialization import serialize_item
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.errors import register_error_handlers

WriteService = ItemService | AggregatorService

logger = logging.getLogger(__name__)
_TEMPLATES_DIR = Path(__file__).parent / "templates"
_STATIC_DIR = Path(__file__).parent / "static"


def create_app(*, service: WriteService, settings: Settings | None = None) -> Veloce:
    """Factory that wires middleware, error handlers, and routes onto a Veloce instance."""

    @asynccontextmanager
    async def _lifespan(app: Veloce):  # type: ignore[no-untyped-def]
        try:
            yield
        finally:
            svc = getattr(app.state, "service", None)
            if svc is not None:
                adapter = getattr(svc, "_adapter", None)
                if adapter is not None:
                    await adapter.close()

    app = Veloce(title="NotesMCP", lifespan=_lifespan)
    app.state.service = service
    app.state.settings = settings or Settings()
    app.state.templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
    app.state.dashboard = DashboardService(service=service, settings=app.state.settings)
    # Strong refs to fire-and-forget source sync tasks; prevents GC mid-flight.
    app.state.bg_tasks = set()
    app.mount_static(prefix="/static", directory=str(_STATIC_DIR))

    @app.middleware("http")  # type: ignore[untyped-decorator]
    async def _request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:8]
        logger.info(
            "http",
            extra={"request_id": rid, "path": request.url.path, "method": request.method},
        )
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        return response

    @app.get("/health")
    async def _health() -> dict[str, str]:
        return {"status": "ok"}

    register_error_handlers(app)
    _register_ui_routes(app)
    register_api_routes(app, service)
    return app


def register_api_routes(app: Veloce, svc: WriteService) -> None:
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


def _register_ui_routes(app: Veloce) -> None:
    from veloce import RedirectResponse

    from notesmcp.core.models import ItemQuery

    svc: WriteService = app.state.service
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
        # svc.search() doesn't yet accept source=; surfaced as a feature gap.
        items = await svc.search(q) if q else []
        agg = _agg(source)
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
        return templates.TemplateResponse(
            "item.html",
            {
                "item": view.item,
                "project_name": view.project_name,
                "tag_names": view.tag_names,
                "blockers": view.blockers,
                "blocked_by": view.blocked_by,
                "rendered_body": render_markdown(view.item.body),
            },
        )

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


def main() -> None:
    import asyncio
    import sys

    import uvicorn

    # On Windows, psycopg3 async requires SelectorEventLoop. The MCP stdio
    # server keeps the default Proactor loop (stdin handling). The web view
    # runs in its own process and uses Selector.
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    async def _serve() -> None:
        # Build adapter + service inside the running event loop so aiosqlite/psycopg
        # connections are tied to the loop that will actually drive them. Veloce is
        # ASGI-compatible; uvicorn drives it the same way it drives FastAPI/Starlette.
        service = await build_service(settings)
        app = create_app(service=service, settings=settings)
        config = uvicorn.Config(
            app, host=settings.web_host, port=settings.web_port, log_config=None
        )
        await uvicorn.Server(config).serve()

    asyncio.run(_serve())
