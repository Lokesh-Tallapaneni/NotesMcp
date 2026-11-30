from __future__ import annotations

import asyncio
import logging
import mimetypes
import secrets
from collections.abc import Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from typing import Any

from jinja2 import TemplateError
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest
from veloce import (
    CSPMiddleware,
    FixedWindow,
    GZipMiddleware,
    Jinja2Templates,
    JSONResponse,
    RateLimitMiddleware,
    Request,
    RequestIDMiddleware,
    RequestMetrics,
    Response,
    SecurityHeadersMiddleware,
    SlidingWindow,
    TokenBucket,
    Veloce,
    has_request_context,
)
from veloce import request as current_request
from veloce.metrics import instrument_with_prometheus
from veloce.observability import instrument_access_log

from notesmcp.aggregator import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.master_key import MasterKey
from notesmcp.mcp_surface import install_argument_check
from notesmcp.security.api_key_middleware import (
    build_api_key_gate,
    is_loopback_peer,
    rate_limit_key,
)
from notesmcp.security.middleware import build_gate, is_https_request
from notesmcp.security.settings_store import AppSettingsStore
from notesmcp.services.sources import source_state
from notesmcp.services.types import WriteService
from notesmcp.web import router as routes_main
from notesmcp.web import state as app_state
from notesmcp.web.api import API_PREFIX
from notesmcp.web.api import agents_ws as routes_agents_ws
from notesmcp.web.api import settings as routes_settings_api
from notesmcp.web.api.events import BG_CONCURRENCY
from notesmcp.web.errors import register_error_handlers
from notesmcp.web.pages import settings as routes_settings
from notesmcp.whats_new import latest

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
# deployment, so state-per-worker matches state-per-cluster). A request the
# API-key gate verified is keyed by its key prefix (``rate_limit_key``), so
# agents sharing loopback or a reverse proxy get separate budgets. A signed-in
# browser is keyed by its session, anything else by the client address the
# trust policy resolves (the browser's, behind a declared proxy).
#
# Default budget covers routine UI + JSON traffic; overrides tighten the
# handful of endpoints where a single client burst is actively hostile
# (login brute-force, API-key mint spam, webhook floods, sync fan-out).
#
# The name="ratelimit" tag lets specific routes opt out via
# ``exclude_middleware=["ratelimit"]`` (used for /health, /metrics, and the
# SSE stream at /api/v1/events — long-lived monitoring or streaming, where a
# 429 would break the observed contract).
_RATE_LIMIT_DEFAULT: SlidingWindow = SlidingWindow(limit=600, window=60)


class _ApiRateLimit(RateLimitMiddleware):
    """The per-client limit, minus static files.

    A page is one or two dozen requests, most of them static assets; counting those spent the
    API budget, and a refused stylesheet left the page unstyled. ``mount_static`` routes cannot
    take ``exclude_middleware``, so the prefix is skipped here.
    """

    async def process_request(self, request: Request) -> Response | None:
        if request.path.startswith(_STATIC_PREFIX):
            return None
        return await super().process_request(request)


_RATE_LIMIT_OVERRIDES: dict[str, Any] = {
    # Auth surface — brute-force protection. TokenBucket lets a legitimate
    # user retry a mistyped password without paying the full window; the
    # steady-state rate is what pins the ceiling.
    "/settings/login": TokenBucket(rate=10, per=60, burst=5),
    # Session lifecycle. Logout is one call per real user; capping it stops
    # a hostile writer from burning through their own session cookies to
    # invalidate other tabs.
    "/settings/logout": FixedWindow(limit=30, window=60),
    "/setup": FixedWindow(limit=10, window=60),
    # API-key mint / revoke — rare, expensive operations that also touch
    # the credential store's crypto path.
    "/api/v1/settings/api-keys": FixedWindow(limit=30, window=60),
    "/api/v1/settings/api-keys/{prefix}/revoke": FixedWindow(limit=30, window=60),
    "/api/v1/settings/master-key": FixedWindow(limit=10, window=60),
    "/api/v1/settings/sign-in-password": FixedWindow(limit=10, window=60),
    "/api/v1/settings/connect-ai": FixedWindow(limit=20, window=60),
    "/api/v1/settings/connect-phone": FixedWindow(limit=20, window=60),
    "/api/v1/settings/security": FixedWindow(limit=60, window=60),
    # Webhook receivers — replay-guarded, but a burst of HMAC-valid deliveries
    # still costs CPU to verify. 120/min ≈ 2/s per source per client.
    "/webhooks/{source}": SlidingWindow(limit=120, window=60),
    # Sync fan-out — each call kicks a background task that can hit external
    # APIs and burn rate-limit budget. 30/min per client is generous for a
    # human clicking "sync now" and tight enough to stop a scripted loop.
    # Per-backend concrete sync routes (backends.py) — one entry per
    # backend since the parametric /api/v1/sources/{name}/sync route was
    # retired in the C2 dedup.
    "/api/v1/sources/github/sync": FixedWindow(limit=30, window=60),
    "/api/v1/sources/todoist/sync": FixedWindow(limit=30, window=60),
    "/api/v1/sources/azure/sync": FixedWindow(limit=30, window=60),
    "/api/v1/sources/notion/sync": FixedWindow(limit=30, window=60),
    "/api/v1/sources/blob/sync": FixedWindow(limit=30, window=60),
    "/api/v1/sources/sync-all": FixedWindow(limit=10, window=60),
    # Agent messaging — sender-side budget layered on top of the per-pair
    # backpressure gate (1000 unacked in messaging.send). This caps how fast
    # one identity can mint new messages regardless of recipient.
    "/api/v1/agents/send": SlidingWindow(limit=120, window=60),
    "/api/v1/agents/register": FixedWindow(limit=20, window=60),
    "/api/v1/agents/drain": SlidingWindow(limit=300, window=60),
    "/api/v1/agents/recv": SlidingWindow(limit=300, window=60),
}


_CSP_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self' {nonce}",
        "style-src 'self' 'unsafe-inline'",
        "font-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    )
)

_TEMPLATES_DIR = Path(__file__).parent / "templates"
_STATIC_DIR = Path(__file__).parent / "static"
_STATIC_PREFIX = "/static/"


def _may_see_key_details(request: Any) -> bool:
    if request is None:
        return False
    if is_loopback_peer(request.client, request.headers):
        return True
    return bool(getattr(request.state, "signed_in", False))


def _source_names(app: Veloce) -> list[str]:
    """The enabled sources, rendered into the shell so source chips are decided on first paint."""
    svc = app.state.get("service")
    return list(svc.sources) if isinstance(svc, AggregatorService) else []


@cache
def _release() -> str:
    """The newest release heading, rendered into the shell so a page can skip asking for it."""
    return latest()[0]


def _server_zone(app: Veloce) -> str:
    """The zone whose "today" it is, rendered into the shell so a page need not ask for it."""
    svc = app.state.get("service")
    return svc.local_day.zone_name if isinstance(svc, AggregatorService) else "UTC"


def warm_templates(templates: Jinja2Templates) -> int:
    """Compile every template once, so the first request for a page does not read it from disk.

    Jinja loads a template lazily; the first render after a restart used to hold the event loop for
    about 100 ms while the file was read (the loop watchdog logged it). A template that does not
    compile is logged here and skipped; the page that uses it reports the real error when opened.
    """
    compiled = 0
    for name in templates.env.list_templates(extensions=["html"]):
        try:
            templates.get_template(name)
            compiled += 1
        except TemplateError:
            logger.exception("template did not compile", extra={"template": name})
    return compiled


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
        # Templates get ``request``/``csp_nonce`` from Veloce 0.14+; the CSRF
        # path still needs the current request. Fall back to the ``request``
        # proxy so handlers do not have to thread it through explicitly.
        request = context.get("request")
        if request is None and has_request_context():
            request = current_request
        # The key's origin and file path are shown only to the owner: this machine or a session.
        mk = self._app.state.get("master_key") if _may_see_key_details(request) else None
        context.setdefault("master_key_source", getattr(mk, "source", None))
        context.setdefault("master_key_path", str(getattr(mk, "path", "") or ""))
        context.setdefault("source_names", _source_names(self._app))
        context.setdefault("server_zone", _server_zone(self._app))
        context.setdefault("release", _release())
        if request is not None and "csrf_token" not in context:
            from notesmcp.web.pages.settings import current_csrf_token

            context["csrf_token"] = current_csrf_token(request)
        return super().TemplateResponse(
            name,
            context,
            status_code,
            headers,
            media_type=media_type,
            background=background,
        )


_HSTS_VALUE = "max-age=31536000"


async def _strict_transport_security(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Pin browsers to https, sent only when the browser actually used https."""
    response = await call_next(request)
    if is_https_request(request):
        response.headers["Strict-Transport-Security"] = _HSTS_VALUE
    return response


_IMMUTABLE = "public, max-age=31536000, immutable"
# Not every platform's MIME table knows woff2 (Windows often does not).
mimetypes.add_type("font/woff2", ".woff2")


async def _static_cache_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Versioned assets never change under their URL, so a browser keeps them for a year.

    Pages ask for ``/static/x.css?v=<asset version>`` and fonts carry their version in the file
    name; anything else under ``/static`` keeps the server's default (an hour, revalidated).
    """
    response = await call_next(request)
    path = request.url.path
    versioned = "v" in request.query_params or path.startswith(_STATIC_PREFIX + "fonts/")
    if response.status_code == 200 and path.startswith(_STATIC_PREFIX) and versioned:
        response.headers["Cache-Control"] = _IMMUTABLE
    return response


def _build_middleware_stack(app: Veloce, service: WriteService) -> None:
    """Install the request-side middleware chain onto ``app``.

    Registration order = request order; response order is reversed. Veloce
    built-ins cover request-ID, static security headers, CSP + nonce
    plumbing, and gzip. Access logging + Prometheus metrics ride on
    ``add_instrumentation`` hooks (see ``_install_observability``), not
    middleware.

    Aggregator-mode extras (AppSettings + API-key gates) are conditional on
    ``service`` being an AggregatorService — ItemService deployments share
    the same trust posture as MCP stdio (process-owner trust).
    """
    app.add_middleware(RequestIDMiddleware, header_name="X-Request-ID")
    app.add_middleware(SecurityHeadersMiddleware, referrer_policy="same-origin")
    app.add_http_middleware(_strict_transport_security)
    app.add_http_middleware(_static_cache_headers)
    app.add_middleware(CSPMiddleware, policy=_CSP_POLICY)
    # gzip skips small payloads and text/event-stream (SSE would buffer).
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    # Per-client rate limit — see _RATE_LIMIT_DEFAULT / _RATE_LIMIT_OVERRIDES.
    # Named so /health, /metrics, and /api/v1/events can opt out via the route
    # decorator's exclude_middleware kwarg. Default backend is the async
    # InMemoryRateLimitBackend that ships with the strategy.
    #
    # Aggregator-only routers (/settings/*, /api/v1/agents/*) are mounted only in
    # AggregatorService deployments; strict_overrides=False downgrades the
    # matching overrides to a warning in single-backend mode instead of
    # failing startup, so both deployments share one static override map.
    app.add_middleware(
        _ApiRateLimit,
        strategy=_RATE_LIMIT_DEFAULT,
        overrides=_RATE_LIMIT_OVERRIDES,
        strict_overrides=False,
        key_func=rate_limit_key,
        name="ratelimit",
    )
    # Session + CSRF gate for every /settings/* path (except /login and
    # /logout). Replaces the per-handler @require_master_session decorator
    # that used to sit on 9 individual handlers.
    app.add_middleware(routes_settings.SettingsAuthMiddleware, name="settings_auth")

    # The gating middleware needs the aggregator's UnifiedCache as its
    # backing store. Defaults stay permissive until the operator writes
    # settings via /settings/security.
    if isinstance(service, AggregatorService):
        app.state.app_settings_store = AppSettingsStore(cache=service.cache)
        app.add_http_middleware(build_gate(app.state.app_settings_store))
        # API key gate runs after the IP/origin gate so a banned IP can't
        # mint or test tokens even on /api/v1/*.
        app.add_http_middleware(build_api_key_gate(service.cache))

    # Exception logger — preserves the traceback and correlation id that
    # would otherwise be lost when Veloce's default handler turns an
    # uncaught error into a 500. instrument_access_log fires AFTER
    # response and doesn't carry exc_info, so this stays as a separate
    # middleware.
    @app.add_http_middleware
    async def _log_uncaught(request: Request, call_next):  # type: ignore[no-untyped-def]
        try:
            return await call_next(request)
        except Exception:
            logger.exception(
                "http_error",
                extra={
                    "request_id": request_id(request),
                    "path": request.url.path,
                    "method": request.method,
                },
            )
            raise


_GAUGES_ATTR = "runtime_gauges"


def _runtime_gauges(app: Veloce, registry: CollectorRegistry) -> dict[str, Gauge]:
    gauges: dict[str, Gauge] | None = getattr(app.state, _GAUGES_ATTR, None)
    if gauges is None:
        gauges = {
            "items": Gauge(
                "notesmcp_source_items_cached",
                "Items cached per source",
                ["source"],
                registry=registry,
            ),
            "age": Gauge(
                "notesmcp_source_last_sync_age_seconds",
                "Seconds since the source last synced",
                ["source"],
                registry=registry,
            ),
            "failing": Gauge(
                "notesmcp_source_failing",
                "1 when the source's last sync failed",
                ["source"],
                registry=registry,
            ),
            "sse": Gauge(
                "notesmcp_sse_subscribers", "Connected SSE subscribers", registry=registry
            ),
        }
        setattr(app.state, _GAUGES_ATTR, gauges)
    return gauges


async def _refresh_runtime_gauges(app: Veloce, registry: CollectorRegistry) -> None:
    """Scrape-time snapshot of sync lag, cache size and SSE load (aggregator mode only)."""
    gauges = _runtime_gauges(app, registry)
    service = app_state.service(app)
    if not isinstance(service, AggregatorService):
        return
    gauges["sse"].set(service.event_subscriber_count())
    for card in await service.list_sources():
        if card.unconfigured:
            continue
        gauges["items"].labels(card.name).set(card.items_total)
        if card.last_sync_age_secs is not None:
            gauges["age"].labels(card.name).set(card.last_sync_age_secs)
        gauges["failing"].labels(card.name).set(1 if card.health == "red" else 0)


async def _readiness(app: Veloce) -> Response:
    """Ready when the database answers; stale or failing sources degrade but do not fail."""
    service = app_state.service(app)
    counts = {"ok": 0, "stale": 0, "failing": 0, "not_configured": 0}
    try:
        if isinstance(service, AggregatorService):
            async with service.cache.connect() as conn:
                await conn.execute("SELECT 1")
            for card in await service.list_sources():
                if not card.is_remote:
                    continue
                if card.unconfigured:
                    counts["not_configured"] += 1
                    continue
                state = source_state(card.health)
                counts[state] += 1
    except Exception:
        logger.exception("readiness_check_failed")
        return JSONResponse(
            {"status": "unavailable", "database": "unavailable", "sources": counts},
            status_code=503,
        )
    status = "ready" if not (counts["stale"] or counts["failing"]) else "degraded"
    return JSONResponse({"status": status, "database": "ok", "sources": counts})


def _install_observability(app: Veloce) -> CollectorRegistry:
    """Wire up /health, /metrics, access log, and Prometheus hooks.

    Returns the per-app ``CollectorRegistry`` (also stashed on
    ``app.state.metrics_registry``) so callers can inspect it in tests.

    Three ``add_instrumentation`` hooks fire in order:
      1) ``instrument_access_log`` emits one JSON access-log record per
         request (or MCP tool call) on the ``veloce.access`` logger.
      2) ``instrument_with_prometheus`` registers ``http_requests_total``
         + ``http_request_duration_seconds`` series, labeled by method /
         route template / status group. Route TEMPLATE is the safe
         aggregation key — an attacker-controlled path can't explode
         label cardinality.
      3) ``_elevate_error_logs`` re-emits 4xx/5xx as WARNING/ERROR so JSON
         log consumers can filter without a level->status join.

    Per-app CollectorRegistry — prometheus_client's default REGISTRY is a
    process-global singleton, so instrumenting twice (test suite spawning
    many create_app calls; two apps in the same process) raises
    "Duplicated timeseries". Binding to our own registry isolates the
    app's series and lets /metrics render from that same registry.
    """

    # Health + metrics opt out of the rate limiter (monitoring probes hit
    # these constantly; a 429 here would confuse the observability layer
    # more than it protects us).
    # ``instance_id`` tells a client it reached the same server as before (another address, a
    # restart and an upgrade keep it); it is random, so it reveals nothing about the server.
    @app.get("/health", exclude_middleware=["ratelimit"])
    async def _health() -> dict[str, str]:
        store: AppSettingsStore | None = app.state.get("app_settings_store")
        if store is None:
            return {"status": "ok"}
        return {"status": "ok", "instance_id": await store.instance_id()}

    # Liveness (process is up) and readiness (database reachable) probes for load balancers and
    # uptime monitors. Neither needs a key and neither reveals item or source names.
    @app.get("/healthz", exclude_middleware=["ratelimit"])
    async def _healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", exclude_middleware=["ratelimit"])
    async def _readyz() -> Response:
        return await _readiness(app)

    metrics_registry = CollectorRegistry()
    app.state.metrics_registry = metrics_registry

    @app.get("/metrics", exclude_middleware=["ratelimit"])
    async def _metrics() -> Response:
        await _refresh_runtime_gauges(app, metrics_registry)
        return Response(
            body=generate_latest(metrics_registry),
            content_type=CONTENT_TYPE_LATEST,
        )

    # Named explicitly so Veloce does not attach its own stderr handler: that one wrote a second,
    # unfiltered copy of every line on the event loop, past redaction and the background writer.
    instrument_access_log(app, json=True, logger=logging.getLogger("veloce.access"))
    instrument_with_prometheus(
        app,
        registry=metrics_registry,
        exclude_routes=("/health", "/healthz", "/readyz", "/metrics"),
    )

    def _elevate_error_logs(m: RequestMetrics) -> None:
        if m.status_code < 400:
            return
        level = logging.ERROR if m.status_code >= 500 else logging.WARNING
        logger.log(
            level,
            "http_error_response" if m.status_code >= 500 else "http_client_error",
            extra={
                "path": m.path,
                "route": m.route,
                "method": m.method,
                "status": m.status_code,
                "duration_ms": int(m.duration_ms),
            },
        )

    app.add_instrumentation(_elevate_error_logs)
    return metrics_registry


def _mount_routers(app: Veloce, service: WriteService) -> None:
    """Register error handlers + include the router tree.

    Every ``@router`` handler in ``web/pages`` and ``web/api`` is mounted via the
    composite in ``routes_main.router`` — HTML pages, JSON APIs, and
    ``expose_as_mcp_tool=True`` handlers all in one tree. MCP-tagged
    routes are exposed as MCP tools when ``app.mount_mcp()`` is called
    by the entry point.

    Settings + agents-ws routers depend on aggregator-only state
    (``_sources``, ``_credential_store``). ItemService deployments leave
    ``/settings``, ``/api/v1/settings`` and ``/api/v1/agents/ws`` unmounted (404).
    """
    register_error_handlers(app)
    install_argument_check(app)
    app.include_router(routes_main.router)
    if isinstance(service, AggregatorService):
        app.include_router(routes_settings.router)
        app.include_router(routes_settings_api.router, prefix=API_PREFIX)
        app.include_router(routes_agents_ws.router, prefix=API_PREFIX)


def create_app(
    *,
    service: WriteService,
    settings: Settings | None = None,
    master_key: MasterKey | None = None,
) -> Veloce:
    """Factory that wires middleware, error handlers, and routes onto a Veloce instance."""

    @asynccontextmanager
    async def _lifespan(app: Veloce):  # type: ignore[no-untyped-def]
        templates = app.state.get("templates")
        if templates is not None:
            await asyncio.to_thread(warm_templates, templates)
        try:
            yield
        finally:
            # Drain any in-flight background tasks (sync-all, webhook-triggered
            # syncs, dashboard on-access kicks) BEFORE closing the adapter so
            # they don't get killed mid-write against a torn-down DB handle.
            bg: set[Any] = app.state.get("bg_tasks") or set()
            if bg:
                for t in list(bg):
                    t.cancel()
                await asyncio.gather(*list(bg), return_exceptions=True)
            svc = app.state.get("service")
            if svc is not None:
                if isinstance(svc, AggregatorService):
                    await svc.stop_background_sync()
                    await svc.close_adapter()
                else:
                    await svc.close()

    # `description` flows into `MCPServer.server_instructions` and out as
    # `serverInfo.instructions` on MCP initialize — clients like Claude Code
    # and Gemini CLI auto-inject that text into the model's system prompt.
    from notesmcp.agents.mcp_instructions import INSTRUCTIONS as _MCP_INSTRUCTIONS

    app = Veloce(title="NotesMCP", description=_MCP_INSTRUCTIONS, lifespan=_lifespan)
    # Cap request body size at the wire before dispatch — Veloce buffers the
    # whole body during dispatch, so per-handler size checks fire too late.
    # 8 MiB is generous for /api/v1/items (screenshot data-URIs in note bodies)
    # while still bounding attacker-controlled webhook payloads. Webhooks
    # additionally cap themselves at WEBHOOK_MAX_BODY_BYTES (1 MiB) inside
    # the handler to keep HMAC verification work bounded.
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
    app.state.service = service
    app.state.settings = settings or Settings()
    if app.state.settings.event_loop_watchdog:
        app.config["EVENT_LOOP_WATCHDOG"] = True
    app.state.master_key = master_key
    app.state.setup_token = secrets.token_urlsafe(18)  # printed in the console; guards /setup
    app.state.templates = _AppStateTemplates(directory=str(_TEMPLATES_DIR), app=app)
    # `safe_url` filter — for any URL derived from upstream provider payloads
    # (external_url on items, comment attachments, etc). Only http/https/mailto
    # survive; javascript:, data:text/html:, vbscript:, file:, and unknown
    # schemes collapse to an empty string. Templates render `{{ url|safe_url }}`
    # into href attributes to close XSS via `javascript:foo()`.
    from notesmcp.services.markdown import safe_url
    from notesmcp.web.pages._render import ASSET_VERSION

    app.state.templates.env.filters["safe_url"] = safe_url
    app.state.templates.env.globals["asset_v"] = ASSET_VERSION
    from notesmcp.services.dates import format_human_date

    display_tz = app.state.settings.display_timezone
    app.state.templates.env.filters["human_date"] = lambda value, with_time=False: (
        format_human_date(value, tz_name=display_tz, with_time=with_time)
    )
    # In-process wake registry for agent_recv waiters. Single instance shared
    # across requests so a writer's wake() reaches every concurrent waiter.
    from notesmcp.agents.wake_registry import WakeRegistry as _WakeRegistry

    app.state.wake_registry = _WakeRegistry()
    # Strong refs to fire-and-forget source sync tasks; prevents GC mid-flight.
    app.state.bg_tasks = set()
    app.state.bg_semaphore = asyncio.Semaphore(BG_CONCURRENCY)
    app.mount_static(prefix=_STATIC_PREFIX.rstrip("/"), directory=str(_STATIC_DIR))

    _build_middleware_stack(app, service)
    _install_observability(app)
    _mount_routers(app, service)
    # NOTE: the MCP transport is NOT mounted here — the entry point picks
    # it based on flag. ``notesmcp`` (stdio default) → mount_mcp(stdio);
    # ``notesmcp --web`` → mount_mcp(http, path=/mcp) + uvicorn. Both call
    # the SAME create_app; only the transport differs.
    return app


# Entry point lives in ``notesmcp.entrypoint:main``. Use ``notesmcp --web``
# to run the web app. This module keeps ``create_app`` — tests import it
# to spin up the app without running uvicorn.
