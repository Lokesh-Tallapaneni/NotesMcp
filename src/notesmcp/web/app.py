from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.logging_setup import configure_logging
from notesmcp.web.errors import register_error_handlers

logger = logging.getLogger(__name__)
_TEMPLATES_DIR = Path(__file__).parent / "templates"


def create_app(*, service: ItemService, settings: Settings | None = None) -> FastAPI:
    """Factory that wires middleware, error handlers, and routes onto a FastAPI instance."""
    app = FastAPI(title="NotesMCP")
    app.state.service = service
    app.state.settings = settings or Settings()
    app.state.templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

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
        buckets = svc.today()
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": "Today",
                "items": list(buckets.overdue) + list(buckets.due_today),
                "projects": svc.list_projects(),
            },
        )

    @app.get("/inbox")
    async def _inbox(request: Request):  # type: ignore[no-untyped-def]
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": "Inbox",
                "items": svc.inbox(),
                "projects": svc.list_projects(),
            },
        )

    @app.get("/project/{project_id}")
    async def _project(request: Request, project_id: str):  # type: ignore[no-untyped-def]
        project = svc.get_project(project_id)  # type: ignore[arg-type]
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": project.name,
                "items": svc.find_items(ItemQuery(project_id=project_id)),  # type: ignore[arg-type]
                "projects": svc.list_projects(),
            },
        )

    @app.get("/tag/{name}")
    async def _tag(request: Request, name: str):  # type: ignore[no-untyped-def]
        tags = {t.name: t.id for t in svc.list_tags()}
        items = []
        if name in tags:
            items = svc.find_items(ItemQuery(tag_ids=frozenset([tags[name]])))
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": f"Tag: {name}",
                "items": items,
                "projects": svc.list_projects(),
            },
        )

    @app.get("/search")
    async def _search(request: Request, q: str = ""):  # type: ignore[no-untyped-def]
        items = svc.search(q) if q else []
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "view_title": f"Search: {q}",
                "items": items,
                "projects": svc.list_projects(),
            },
        )

    @app.get("/api/items/{item_id}")
    async def _get_item(item_id: str) -> JSONResponse:
        view = svc.get_item(item_id)  # type: ignore[arg-type]
        return JSONResponse(
            {"id": view.item.id, "title": view.item.title, "project_name": view.project_name}
        )


def main() -> None:
    import uvicorn

    settings = Settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    service = build_service(settings)
    app = create_app(service=service, settings=settings)
    uvicorn.run(app, host=settings.web_host, port=settings.web_port, log_config=None)
