from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from veloce import Jinja2Templates, Request, Response, Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.credentials.master_key import MasterKey
from notesmcp.logging_setup import configure_logging
from notesmcp.registry import mount_all
from notesmcp.security.api_key_middleware import build_api_key_gate
from notesmcp.security.middleware import build_gate
from notesmcp.security.settings_store import AppSettingsStore
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.errors import register_error_handlers
from notesmcp.web.routes import agents_ws as routes_agents_ws
from notesmcp.web.routes import main as routes_main
from notesmcp.web.routes import settings as routes_settings

WriteService = ItemService | AggregatorService

logger = logging.getLogger(__name__)
_TEMPLATES_DIR = Path(__file__).parent / "templates"
_STATIC_DIR = Path(__file__).parent / "static"


class _AppStateTemplates(Jinja2Templates):
    """Jinja2Templates that auto-injects master_key context from ``app.state``.

    Lets the shared ``_auto_key_banner.html`` partial render on every page
    without each route remembering to thread the context through. Reads
    ``app.state.master_key`` lazily on each render so rotation reflects.
    """

    def __init__(self, *, directory: str, app: Veloce) -> None:
        super().__init__(directory=directory)
        self._app = app

    def TemplateResponse(
        self,
        name: str | Sequence[str],
        context: dict[str, Any],
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        *,
        media_type: str | None = None,
        background: Any = None,
    ) -> Response:
        mk = getattr(self._app.state, "master_key", None)
        context.setdefault("master_key_source", getattr(mk, "source", None))
        context.setdefault("master_key_path", str(getattr(mk, "path", "") or ""))
        return super().TemplateResponse(
            name,
            context,
            status_code,
            headers,
            media_type=media_type,
            background=background,
        )


def create_app(
    *,
    service: WriteService,
    settings: Settings | None = None,
    master_key: MasterKey | None = None,
) -> Veloce:
    """Factory that wires middleware, error handlers, and routes onto a Veloce instance."""

    @asynccontextmanager
    async def _lifespan(app: Veloce):  # type: ignore[no-untyped-def]
        try:
            yield
        finally:
            # Drain any in-flight background tasks (sync-all, webhook-triggered
            # syncs, dashboard on-access kicks) BEFORE closing the adapter so
            # they don't get killed mid-write against a torn-down DB handle.
            bg: set[Any] = getattr(app.state, "bg_tasks", set())
            if bg:
                for t in list(bg):
                    t.cancel()
                await asyncio.gather(*list(bg), return_exceptions=True)
            svc = getattr(app.state, "service", None)
            if svc is not None:
                if isinstance(svc, AggregatorService):
                    await svc.stop_background_sync()
                    await svc.close_adapter()
                else:
                    await svc._adapter.close()

    app = Veloce(title="NotesMCP", lifespan=_lifespan)
    # Cap request body size at the wire before dispatch — Veloce buffers the
    # whole body during dispatch, so per-handler size checks fire too late.
    # 8 MiB is generous for /api/items (screenshot data-URIs in note bodies)
    # while still bounding attacker-controlled webhook payloads. Webhooks
    # additionally cap themselves at WEBHOOK_MAX_BODY_BYTES (1 MiB) inside
    # the handler to keep HMAC verification work bounded.
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
    app.state.service = service
    app.state.settings = settings or Settings()
    app.state.master_key = master_key
    app.state.templates = _AppStateTemplates(directory=str(_TEMPLATES_DIR), app=app)
    # `safe_url` filter — for any URL derived from upstream provider payloads
    # (external_url on items, comment attachments, etc). Only http/https/mailto
    # survive; javascript:, data:text/html:, vbscript:, file:, and unknown
    # schemes collapse to an empty string. Templates render `{{ url|safe_url }}`
    # into href attributes to close XSS via `javascript:foo()`.
    from notesmcp.web.markdown import safe_url

    app.state.templates.env.filters["safe_url"] = safe_url
    app.state.dashboard = DashboardService(service=service, settings=app.state.settings)
    # In-process wake registry for agent_recv waiters. Single instance shared
    # across requests so a writer's wake() reaches every concurrent waiter.
    from notesmcp.agents.mcp_instructions import apply as _apply_mcp_instructions
    from notesmcp.agents.wake_registry import WakeRegistry as _WakeRegistry

    app.state.wake_registry = _WakeRegistry()
    # Inject `instructions` into the MCP initialize response so clients that
    # honour it (Claude Code, Gemini CLI) auto-load the agent-messaging
    # protocol primer into the model's system prompt every turn.
    _apply_mcp_instructions()
    # Strong refs to fire-and-forget source sync tasks; prevents GC mid-flight.
    app.state.bg_tasks = set()
    app.mount_static(prefix="/static", directory=str(_STATIC_DIR))

    # The gating middleware needs the aggregator's UnifiedCache as its
    # backing store. ItemService (used by direct-backend deployments and a
    # subset of tests) has no cache, so the gate is only mounted when an
    # aggregator is active. Defaults stay permissive until the operator
    # writes settings via /settings/security.
    if isinstance(service, AggregatorService):
        app.state.app_settings_store = AppSettingsStore(cache=service.cache)
        app.middleware("http")(build_gate(app.state.app_settings_store))
        # API key gate runs after the IP/origin gate so a banned IP can't
        # mint or test tokens even on /api/*. Mounted only when an aggregator
        # is active (ItemService deployments share the same posture as MCP
        # stdio: process-owner trust).
        app.middleware("http")(build_api_key_gate(service.cache))

    @app.middleware("http")  # type: ignore[untyped-decorator]
    async def _request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:8]
        # Log AFTER the response so status + duration are captured; 4xx and
        # 5xx get elevated levels so failures are visible in default logs.
        started = asyncio.get_event_loop().time()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "http_error",
                extra={
                    "request_id": rid,
                    "path": request.url.path,
                    "method": request.method,
                    "duration_ms": int((asyncio.get_event_loop().time() - started) * 1000),
                },
            )
            raise
        duration_ms = int((asyncio.get_event_loop().time() - started) * 1000)
        status = int(getattr(response, "status_code", 0) or 0)
        level = logging.INFO
        if status >= 500:
            level = logging.ERROR
        elif status >= 400:
            level = logging.WARNING
        logger.log(
            level,
            "http",
            extra={
                "request_id": rid,
                "path": request.url.path,
                "method": request.method,
                "status": status,
                "duration_ms": duration_ms,
            },
        )
        response.headers["x-request-id"] = rid
        return response

    @app.get("/health")
    async def _health() -> dict[str, str]:
        return {"status": "ok"}

    register_error_handlers(app)
    mount_all(app, service)
    routes_main.register(app)
    # Settings routes depend on aggregator-only state (_sources, _credential_store).
    # ItemService-backed deployments don't expose them — leave /settings unmounted (404).
    if isinstance(service, AggregatorService):
        routes_settings.register(app, app.state.templates)
        routes_agents_ws.register(app, service)
    # Streamable-HTTP MCP transport at /mcp for remote clients (Claude Code,
    # Cursor over the network). The stdio transport keeps running in the
    # separate notesmcp-mcp binary for local subprocess clients. The same
    # operations registered via mount_all are now reachable both ways. The
    # API-key gate already covers /mcp under the same posture as /api/*.
    app.mount_mcp(transport="http", path="/mcp")
    return app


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
        service, master_key = await build_service(settings)
        if isinstance(service, AggregatorService):
            service.start_background_sync()
        app = create_app(service=service, settings=settings, master_key=master_key)
        config = uvicorn.Config(
            app, host=settings.web_host, port=settings.web_port, log_config=None
        )
        await uvicorn.Server(config).serve()

    asyncio.run(_serve())
