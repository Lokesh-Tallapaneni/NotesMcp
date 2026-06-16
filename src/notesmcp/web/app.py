from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from veloce import Jinja2Templates, Request, Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.logging_setup import configure_logging
from notesmcp.security.middleware import build_gate
from notesmcp.security.settings_store import AppSettingsStore
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.errors import register_error_handlers
from notesmcp.web.routes import main as routes_main
from notesmcp.web.routes import settings as routes_settings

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
                stop_bg = getattr(svc, "stop_background_sync", None)
                if stop_bg is not None:
                    await stop_bg()
                adapter = getattr(svc, "_adapter", None)
                if adapter is not None:
                    await adapter.close()

    app = Veloce(title="NotesMCP", lifespan=_lifespan)
    # Cap request body size at the wire before dispatch — Veloce buffers the
    # whole body during dispatch, so per-handler size checks fire too late.
    from notesmcp.web.routes.main import WEBHOOK_MAX_BODY_BYTES

    app.config["MAX_CONTENT_LENGTH"] = WEBHOOK_MAX_BODY_BYTES
    app.state.service = service
    app.state.settings = settings or Settings()
    app.state.templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
    app.state.dashboard = DashboardService(service=service, settings=app.state.settings)
    # Strong refs to fire-and-forget source sync tasks; prevents GC mid-flight.
    app.state.bg_tasks = set()
    app.mount_static(prefix="/static", directory=str(_STATIC_DIR))

    # The gating middleware needs the aggregator's UnifiedCache as its
    # backing store. ItemService (used by direct-backend deployments and a
    # subset of tests) has no cache, so the gate is only mounted when an
    # aggregator is active. Defaults stay permissive until the operator
    # writes settings via /settings/security.
    cache = getattr(service, "_cache", None)
    if cache is not None:
        app.state.app_settings_store = AppSettingsStore(cache=cache)
        app.middleware("http")(build_gate(app.state.app_settings_store))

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
    routes_main.register(app)
    # Settings routes depend on aggregator-only state (_sources, _credential_store).
    # ItemService-backed deployments don't expose them — leave /settings unmounted (404).
    if isinstance(service, AggregatorService):
        routes_settings.register(app, app.state.templates)
    return app


def register_api_routes(app: Veloce, svc: WriteService) -> None:
    """Re-export of the API route registrar for the MCP stdio server.

    The handlers themselves live in :mod:`notesmcp.web.routes.main`; this
    shim keeps the historical import path stable. The MCP server constructs
    a bare Veloce app without ``app.state.service`` set, so it calls this
    function directly with its own service reference.
    """
    # Stash the service on app.state so the routes module can read it
    # uniformly, then delegate to the private registrar.
    if not hasattr(app.state, "service"):
        app.state.service = svc
    routes_main._register_api_routes(app, svc)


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
        if isinstance(service, AggregatorService):
            service.start_background_sync()
        app = create_app(service=service, settings=settings)
        config = uvicorn.Config(
            app, host=settings.web_host, port=settings.web_port, log_config=None
        )
        await uvicorn.Server(config).serve()

    asyncio.run(_serve())
