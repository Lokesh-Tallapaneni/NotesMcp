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
    # Pages and JSON actions are added in Tasks 28, 29.
    svc: ItemService = app.state.service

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
