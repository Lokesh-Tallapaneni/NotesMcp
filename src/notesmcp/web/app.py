from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import html as _html_lib

from veloce import (
    CSPMiddleware,
    FixedWindow,
    GZipMiddleware,
    HTMLResponse,
    Jinja2Templates,
    LoggingMiddleware,
    RateLimitMiddleware,
    Request,
    RequestIDMiddleware,
    Response,
    SecurityHeadersMiddleware,
    SlidingWindow,
    TokenBucket,
    Veloce,
)
from veloce.contrib.openapi import REDOC_HTML, SWAGGER_HTML
from veloce.middleware.security import csp_nonce as _csp_nonce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.credentials.master_key import MasterKey
from notesmcp.observability import metrics
from notesmcp.observability.operation_metrics import operation_metrics_hook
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


def request_id(request: Request) -> str:
    """Correlation id set by Veloce's RequestIDMiddleware; '-' before it runs.

    Single helper so the ``request._state`` framework-internal access lives
    in exactly one place. A Veloce rename of ``_state`` breaks one helper
    instead of every call site (F15).
    """
    return str(request._state.get("request_id", "-"))

# CSP policy — script-src stays strict (XSS-critical): same-origin plus a
# per-request nonce for the inline <script> blocks that carry Jinja-
# interpolated state (theme bootstrap, console/dashboard hydration, drawer,
# api_keys handlers). Veloce's CSPMiddleware substitutes `{nonce}` per
# request; templates read the nonce via csp_nonce(request) and emit
# `<script nonce="{{ csp_nonce }}">`.
# style-src allows inline because several partials set data-driven inline
# styles (source-bar widths etc.); inline styles carry no code-execution
# risk. font/style external allow-lists are Google Fonts.
# Per-client rate-limit defaults + per-route overrides. Runs in-process on
# the async InMemoryRateLimitBackend that ships with Veloce (single-worker
# deployment, so state-per-worker matches state-per-cluster). Client keys
# come from ``request.client_host``; behind a reverse proxy the middleware
# falls back to the right-most X-Forwarded-For hop, which is the closest
# proxy — the only trustworthy entry in the chain.
#
# Default budget covers routine UI + JSON traffic; overrides tighten the
# handful of endpoints where a single client burst is actively hostile
# (login brute-force, API-key mint spam, webhook floods, sync fan-out).
#
# The name="ratelimit" tag lets specific routes opt out via
# ``exclude_middleware=["ratelimit"]`` (used for /health, /metrics, and the
# SSE stream at /api/events — long-lived monitoring or streaming, where a
# 429 would break the observed contract).
_RATE_LIMIT_DEFAULT: SlidingWindow = SlidingWindow(limit=600, window=60)
_RATE_LIMIT_OVERRIDES: dict[str, Any] = {
    # Auth surface — brute-force protection. TokenBucket lets a legitimate
    # user retry a mistyped password without paying the full window; the
    # steady-state rate is what pins the ceiling.
    "/settings/login": TokenBucket(rate=10, per=60, burst=5),
    # Session lifecycle. Logout is one call per real user; capping it stops
    # a hostile writer from burning through their own session cookies to
    # invalidate other tabs.
    "/settings/logout": FixedWindow(limit=30, window=60),
    # API-key mint / revoke — rare, expensive operations that also touch
    # the credential store's crypto path.
    "/settings/security/api-keys": FixedWindow(limit=10, window=60),
    "/settings/security/api-keys/{prefix}/revoke": FixedWindow(limit=30, window=60),
    "/settings/security/master-key": FixedWindow(limit=10, window=60),
    "/settings/security": FixedWindow(limit=60, window=60),
    # Webhook receivers — replay-guarded, but a burst of HMAC-valid deliveries
    # still costs CPU to verify. 120/min ≈ 2/s per source per client.
    "/webhooks/{source}": SlidingWindow(limit=120, window=60),
    # Sync fan-out — each call kicks a background task that can hit external
    # APIs and burn rate-limit budget. 30/min per client is generous for a
    # human clicking "sync now" and tight enough to stop a scripted loop.
    "/api/dashboard/sync": FixedWindow(limit=30, window=60),
    # Per-backend concrete sync routes (backends.py) — one entry per
    # backend since the parametric /api/sources/{name}/sync route was
    # retired in the C2 dedup.
    "/api/sources/github/sync": FixedWindow(limit=30, window=60),
    "/api/sources/todoist/sync": FixedWindow(limit=30, window=60),
    "/api/sources/azure/sync": FixedWindow(limit=30, window=60),
    "/api/sources/notion/sync": FixedWindow(limit=30, window=60),
    "/api/sources/blob/sync": FixedWindow(limit=30, window=60),
    "/api/sources/sync-all": FixedWindow(limit=10, window=60),
    # Agent messaging — sender-side budget layered on top of the per-pair
    # backpressure gate (1000 unacked in messaging.send). This caps how fast
    # one identity can mint new messages regardless of recipient.
    "/api/agents/send": SlidingWindow(limit=120, window=60),
    "/api/agents/register": FixedWindow(limit=20, window=60),
    "/api/agents/drain": SlidingWindow(limit=300, window=60),
    "/api/agents/recv": SlidingWindow(limit=300, window=60),
}


_CSP_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self' {nonce}",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com",
        "img-src 'self' data:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    )
)

# Docs-page CSP override — Veloce's built-in /docs and /redoc pull Swagger UI
# and ReDoc off cdnjs and include an inline bootstrap <script> block with no
# nonce (veloce/contrib/openapi.py:1699). The base _CSP_POLICY above would
# block all three. `unsafe-inline` is needed for the inline SwaggerUIBundle
# call; browsers ignore it when a nonce is also present, so we drop the
# nonce on these paths only. Applied by `_docs_csp_override` middleware
# (see create_app); every other page keeps the strict nonced policy.
_DOCS_CSP_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com",
        "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com",
        "img-src 'self' data: https://cdnjs.cloudflare.com",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    )
)

# Path predicates for the docs CSP override — matches /docs, /docs/*,
# /redoc, /redoc/*, and the OpenAPI JSON spec. Written as a small helper so
# the middleware body stays a single expression and future doc URLs slot in
# via one string constant instead of another `startswith(...)` branch.
_DOCS_PATH_PREFIXES: tuple[str, ...] = ("/docs", "/redoc")
_DOCS_PATH_EXACT: frozenset[str] = frozenset({"/openapi.json"})


def _is_docs_path(path: str) -> bool:
    return path in _DOCS_PATH_EXACT or any(
        path == p or path.startswith(p + "/") for p in _DOCS_PATH_PREFIXES
    )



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
        # Cookie-bound CSRF token for any settings form rendered on this page.
        request = context.get("request")
        if request is not None and "csrf_token" not in context:
            from notesmcp.web.routes.settings import current_csrf_token

            context["csrf_token"] = current_csrf_token(request)
        # Per-request CSP nonce for inline <script> blocks. Veloce's
        # CSPMiddleware primes the nonce factory on request.state; the helper
        # materializes it lazily so pages without inline scripts pay only for
        # the store. Empty-string fallback keeps templates safe when the
        # middleware isn't installed (mypy-strict tests without full app).
        if request is not None and "csp_nonce" not in context:
            context["csp_nonce"] = _csp_nonce(request) or ""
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
                    await svc.close()

    # docs_url / redoc_url set to None so Veloce does not register its own
    # /docs and /redoc handlers. Our own routes below reuse Veloce's
    # SWAGGER_HTML / REDOC_HTML templates but set the docs-friendly CSP
    # header on the response — CSPMiddleware honours the pre-set header
    # (its process_response skips when the header is already present) so
    # only ONE CSP header ships and the loose docs policy actually wins.
    app = Veloce(
        title="NotesMCP",
        lifespan=_lifespan,
        docs_url=None,
        redoc_url=None,
    )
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

    # Middleware stack (registration order = request order; response order
    # is reversed). Veloce built-ins cover request-ID, structured access
    # logs, static security headers, CSP + nonce plumbing, and gzip. The
    # metrics + status-aware log elevation stay custom because Veloce has
    # no metrics registry built-in and its LoggingMiddleware emits a plain
    # text format without our `extra={request_id, status, duration_ms}`
    # shape that JSON log consumers rely on.
    app.add_middleware(RequestIDMiddleware, header_name="X-Request-ID")
    app.add_middleware(LoggingMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, referrer_policy="same-origin")
    app.add_middleware(CSPMiddleware, policy=_CSP_POLICY)
    # gzip skips small payloads and text/event-stream (SSE would buffer).
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    # Per-client rate limit — see _RATE_LIMIT_DEFAULT / _RATE_LIMIT_OVERRIDES.
    # Named so /health, /metrics, and /api/events can opt out via the route
    # decorator's exclude_middleware kwarg. Default backend is the async
    # InMemoryRateLimitBackend that ships with the strategy.
    app.add_middleware(
        RateLimitMiddleware,
        strategy=_RATE_LIMIT_DEFAULT,
        overrides=_RATE_LIMIT_OVERRIDES,
        name="ratelimit",
    )
    # Session + CSRF gate for every /settings/* path (except /login and
    # /logout). Replaces the per-handler @require_master_session decorator
    # that used to sit on 9 individual handlers.
    app.add_middleware(routes_settings.SettingsAuthMiddleware, name="settings_auth")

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
    async def _observability(request: Request, call_next):  # type: ignore[no-untyped-def]
        # Duration + status-class metrics and the structured error/warn log
        # shape we hand to JSON consumers. Runs after Veloce's RequestID +
        # Logging middleware so `request._state["request_id"]` is populated
        # for the extras dict; falls back to "-" when missing (e.g. an
        # exception before RequestIDMiddleware ran).
        started = asyncio.get_event_loop().time()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "http_error",
                extra={
                    "request_id": request_id(request),
                    "path": request.url.path,
                    "method": request.method,
                    "duration_ms": int((asyncio.get_event_loop().time() - started) * 1000),
                },
            )
            raise
        duration_ms = int((asyncio.get_event_loop().time() - started) * 1000)
        status = int(getattr(response, "status_code", 0) or 0)
        if status >= 500:
            level = logging.ERROR
        elif status >= 400:
            level = logging.WARNING
        else:
            level = logging.DEBUG  # Veloce's LoggingMiddleware already logged the 2xx/3xx at INFO
        if logger.isEnabledFor(level):
            logger.log(
                level,
                "http",
                extra={
                    "request_id": request_id(request),
                    "path": request.url.path,
                    "method": request.method,
                    "status": status,
                    "duration_ms": duration_ms,
                },
            )
        status_class = f"{status // 100}xx" if status else "0xx"
        metrics.registry.inc(
            metrics.HTTP_REQUESTS,
            {"method": request.method, "status": status_class},
        )
        metrics.registry.observe(
            metrics.HTTP_DURATION, float(duration_ms), {"method": request.method}
        )
        return response

    # Health + metrics opt out of the rate limiter (monitoring probes hit
    # these constantly; a 429 here would confuse the observability layer
    # more than it protects us).
    @app.get("/health", exclude_middleware=["ratelimit"])
    async def _health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics", exclude_middleware=["ratelimit"])
    async def _metrics() -> Response:
        return Response(
            body=metrics.render().encode("utf-8"),
            content_type="text/plain; version=0.0.4; charset=utf-8",
        )

    # /docs, /redoc — replacements for Veloce's built-in handlers (disabled
    # via docs_url=None above). Same SWAGGER_HTML / REDOC_HTML template
    # Veloce ships with (cdnjs assets + one inline <script>), but we set
    # the docs-friendly CSP header directly on the response. CSPMiddleware
    # sees the header already present and leaves it alone — one CSP header
    # ships, and the browser actually allows the cdnjs script and the
    # inline SwaggerUIBundle call. /openapi.json is JSON, no CSP concern,
    # but we set the same header for consistency in case a browser opens
    # the raw JSON in a tab that later runs script (defensive; no harm).
    @app.get("/docs")
    async def _swagger_ui() -> Response:
        page = SWAGGER_HTML.format(
            title=_html_lib.escape(app.title),
            openapi_url="/openapi.json",
            ui_params="",
            init_oauth="",
        )
        return HTMLResponse(page, headers={"content-security-policy": _DOCS_CSP_POLICY})

    @app.get("/redoc")
    async def _redoc_ui() -> Response:
        page = REDOC_HTML.format(
            title=_html_lib.escape(app.title),
            openapi_url="/openapi.json",
        )
        return HTMLResponse(page, headers={"content-security-policy": _DOCS_CSP_POLICY})

    register_error_handlers(app)
    # Every @router-registered handler in web/routes/* is mounted via the
    # composite in routes_main.router — HTML pages, JSON APIs, and
    # ``expose_as_mcp_tool=True`` handlers all in one tree. MCP-tagged
    # routes are exposed as MCP tools when app.mount_mcp() is called by
    # the entry point.
    app.include_router(routes_main.router)
    # Per-operation metrics + structured log line, transport-agnostic —
    # fires on both HTTP requests and MCP tool calls (Veloce's
    # add_instrumentation contract).
    app.add_instrumentation(operation_metrics_hook)
    # Settings routes depend on aggregator-only state (_sources, _credential_store).
    # ItemService-backed deployments don't expose them — leave /settings unmounted (404).
    if isinstance(service, AggregatorService):
        app.include_router(routes_settings.router)
        app.include_router(routes_agents_ws.router)
    # NOTE: the MCP transport is NOT mounted here — the entry point picks
    # it based on flag. ``notesmcp`` (stdio default) → mount_mcp(stdio);
    # ``notesmcp --web`` → mount_mcp(http, path=/mcp) + uvicorn. Both call
    # the SAME create_app; only the transport differs.
    return app


# Entry point lives in ``notesmcp.entrypoint:main``. Use ``notesmcp --web``
# to run the web app. This module keeps ``create_app`` — tests import it
# to spin up the app without running uvicorn.
