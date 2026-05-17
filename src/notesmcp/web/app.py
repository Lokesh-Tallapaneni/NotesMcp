from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.logging_setup import configure_logging
from notesmcp.web.errors import register_error_handlers

logger = logging.getLogger(__name__)
_TEMPLATES_DIR = Path(__file__).parent / "templates"
_STATIC_DIR = Path(__file__).parent / "static"


def create_app(*, service: ItemService, settings: Settings | None = None) -> FastAPI:
    """Factory that wires middleware, error handlers, and routes onto a FastAPI instance."""

    @asynccontextmanager
    async def _lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
        try:
            yield
        finally:
            svc = getattr(app.state, "service", None)
            if svc is not None:
                adapter = getattr(svc, "_adapter", None)
                if adapter is not None:
                    await adapter.close()

    app = FastAPI(title="NotesMCP", lifespan=_lifespan)
    app.state.service = service
    app.state.settings = settings or Settings()
    app.state.templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    @app.middleware("http")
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
    _register_routes(app)
    return app


def _register_routes(app: FastAPI) -> None:
    from fastapi.responses import RedirectResponse

    from notesmcp.core.models import ItemQuery

    svc: ItemService = app.state.service
    templates = app.state.templates

    @app.get("/")
    async def _root() -> RedirectResponse:
        return RedirectResponse("/today", status_code=307)

    @app.get("/today")
    async def _today(request: Request):  # type: ignore[no-untyped-def]
        buckets = await svc.today()
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": "Today",
                "items": list(buckets.overdue) + list(buckets.due_today),
                "projects": await svc.list_projects(),
            },
        )

    @app.get("/inbox")
    async def _inbox(request: Request):  # type: ignore[no-untyped-def]
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": "Inbox",
                "items": await svc.inbox(),
                "projects": await svc.list_projects(),
            },
        )

    @app.get("/project/{project_id}")
    async def _project(request: Request, project_id: str):  # type: ignore[no-untyped-def]
        project = await svc.get_project(project_id)  # type: ignore[arg-type]
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": project.name,
                "items": await svc.find_items(ItemQuery(project_id=project_id)),  # type: ignore[arg-type]
                "projects": await svc.list_projects(),
            },
        )

    @app.get("/tag/{name}")
    async def _tag(request: Request, name: str):  # type: ignore[no-untyped-def]
        tags = {t.name: t.id for t in await svc.list_tags()}
        items = []
        if name in tags:
            items = await svc.find_items(ItemQuery(tag_ids=frozenset([tags[name]])))
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": f"Tag: {name}",
                "items": items,
                "projects": await svc.list_projects(),
            },
        )

    @app.get("/search")
    async def _search(request: Request, q: str = ""):  # type: ignore[no-untyped-def]
        items = await svc.search(q) if q else []
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": f"Search: {q}",
                "items": items,
                "projects": await svc.list_projects(),
            },
        )

    @app.get("/item/{item_id}")
    async def _item_page(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        from notesmcp.web.markdown import render_markdown

        view = await svc.get_item(item_id)  # type: ignore[arg-type]
        return templates.TemplateResponse(
            request,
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

    @app.get("/api/items/{item_id}")
    async def _get_item(item_id: str) -> JSONResponse:
        view = await svc.get_item(item_id)  # type: ignore[arg-type]
        return JSONResponse(
            {"id": view.item.id, "title": view.item.title, "project_name": view.project_name}
        )

    @app.post("/api/items")
    async def _create_item(payload: Annotated[dict, Body()]) -> JSONResponse:  # type: ignore[type-arg]
        from notesmcp.mcp_server.tools import _serialize_item

        item = await svc.add_item(
            title=payload.get("title"),
            body=payload.get("body"),
            is_task=bool(payload.get("is_task", False)),
        )
        return JSONResponse(_serialize_item(item))

    @app.post("/api/items/{item_id}/done")
    async def _done(item_id: str) -> JSONResponse:
        from notesmcp.mcp_server.tools import _serialize_item

        return JSONResponse(_serialize_item(await svc.mark_done(item_id)))  # type: ignore[arg-type]

    @app.post("/api/items/{item_id}/undone")
    async def _undone(item_id: str) -> JSONResponse:
        from notesmcp.mcp_server.tools import _serialize_item

        return JSONResponse(_serialize_item(await svc.mark_undone(item_id)))  # type: ignore[arg-type]

    @app.post("/api/items/{item_id}/snooze")
    async def _snooze(item_id: str, payload: Annotated[dict, Body()]) -> JSONResponse:  # type: ignore[type-arg]
        from notesmcp.mcp_server.dates import parse_when
        from notesmcp.mcp_server.tools import _serialize_item

        when = parse_when(payload["until"])
        assert when is not None
        return JSONResponse(_serialize_item(await svc.snooze(item_id, when)))  # type: ignore[arg-type]

    @app.patch("/api/items/{item_id}/body")
    async def _body(item_id: str, payload: Annotated[dict, Body()]) -> JSONResponse:  # type: ignore[type-arg]
        from notesmcp.mcp_server.tools import _serialize_item

        return JSONResponse(_serialize_item(await svc.set_body(item_id, payload["body"])))  # type: ignore[arg-type]

    @app.post("/api/items/{item_id}/archive")
    async def _archive(item_id: str) -> JSONResponse:
        await svc.archive_item(item_id)  # type: ignore[arg-type]
        return JSONResponse({"ok": True})


def main() -> None:
    import asyncio
    import sys

    import uvicorn

    # On Windows, psycopg3 async requires SelectorEventLoop; uvicorn/anyio
    # works on either. Setting the policy here only affects the web view —
    # the MCP stdio server (server.py) keeps the default Proactor loop
    # because stdin handling requires it. Postgres backend not supported on
    # Windows for the MCP server; web view works fine either way.
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    async def _serve() -> None:
        # Build adapter + service inside the running event loop so aiosqlite/psycopg
        # connections are tied to the loop that will actually drive them.
        service = await build_service(settings)
        app = create_app(service=service, settings=settings)
        config = uvicorn.Config(
            app, host=settings.web_host, port=settings.web_port, log_config=None
        )
        await uvicorn.Server(config).serve()

    asyncio.run(_serve())
