from __future__ import annotations

import logging
import re
from typing import Any

from veloce import HTTPException, JSONResponse, Request, Response, Veloce
from veloce.exceptions import RequestValidationError, TooManyRequests

from notesmcp.core.errors import DatabaseBusyError, NotesMCPError, RateLimitedError
from notesmcp.core.limits import MAX_REQUEST_BYTES
from notesmcp.core.paths import API_PREFIX, DESKTOP_PREFIX
from notesmcp.security.errors import Forbidden, SessionExpired
from notesmcp.security.middleware import forbidden_response, session_expired_response
from notesmcp.security.scope import ScopeError
from notesmcp.services import changes
from notesmcp.web import state as app_state
from notesmcp.web.pages._render import render_page

logger = logging.getLogger(__name__)


def _payload(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details or {}}


_REFUSED_VERBS = {
    "attachments": "add_attachment",
}
_ITEM_PATH = re.compile("^" + re.escape(API_PREFIX) + r"/items/([^/]+)(?:/([^/]+))?/?$")


async def _log_refusal(request: Request, exc: ScopeError) -> None:
    """Record that a key was refused a write to an item, so the Activity page can show it."""
    actor = exc.actor
    match = _ITEM_PATH.match(request.url.path or "")
    if exc.logged or actor is None or match is None or request.method == "GET":
        return
    # Over MCP the replayed request carries the route template as its path; the id is a param.
    item_id = str(request.path_params.get("item_id") or match.group(1))
    verb = match.group(2)
    op = _REFUSED_VERBS.get(verb or "", "update_item" if verb is None else verb)
    service = app_state.service(request.app)
    try:
        await changes.record_refused_write(
            service,
            item_id=item_id,
            op=op,
            needed=exc.needed,
            actor=actor,
            request_id=str(rid) if (rid := request.state.get("request_id")) else None,
        )
    except Exception:
        logger.exception("refusal_log_failed", extra={"item_id": item_id})


def _field_name(loc: Any) -> str:
    """``["body", "definition", "fields", 0]`` -> ``definition.fields[0]`` (location dropped)."""
    parts = list(loc) if isinstance(loc, (list, tuple)) else [loc]
    if parts and parts[0] in ("body", "query", "path", "header", "cookie", "form", "file"):
        parts = parts[1:]
    name = ""
    for part in parts:
        name += f"[{part}]" if isinstance(part, int) else (f".{part}" if name else str(part))
    return name or "request"


def framework_validation_payload(exc: RequestValidationError) -> dict[str, Any]:
    """The framework's 422 in the app's ``{code, message, details}`` shape."""
    errors = [
        {"field": _field_name(e.get("loc")), "reason": str(e.get("msg") or "is not valid")}
        for e in (exc.errors or [])
        if isinstance(e, dict)
    ] or [{"field": "request", "reason": "is not valid"}]
    first = errors[0]
    more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
    return _payload(
        "validation",
        f"{first['field']}: {first['reason']}{more}",
        {"field": first["field"], "reason": first["reason"], "errors": errors},
    )


# The framework's own refusals, by status, under the app's codes.
_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "route_not_found",
    405: "method_not_allowed",
    413: "too_large",
}


def framework_error_payload(exc: HTTPException) -> dict[str, Any]:
    """An unknown route, a wrong method or another framework refusal, in the app's error shape."""
    detail = exc.detail
    message = detail if isinstance(detail, str) and detail else f"HTTP {exc.status_code}"
    details: dict[str, Any] = detail if isinstance(detail, dict) else {}
    if exc.status_code == 413:
        details = {**details, "limit_bytes": MAX_REQUEST_BYTES}
    return _payload(_HTTP_CODES.get(exc.status_code, "http_error"), message, details)


# Paths whose callers are programs: they keep the JSON error shape whatever they accept.
_MACHINE_PREFIXES = ("/api/", "/mcp", DESKTOP_PREFIX + "/")


def _wants_page(request: Request) -> bool:
    """A browser asking for HTML with GET or HEAD, outside the API, MCP and desktop paths."""
    path = request.url.path or "/"
    if request.method not in ("GET", "HEAD") or path.startswith(_MACHINE_PREFIXES):
        return False
    return "text/html" in request.headers.get("accept", "")


def _page_not_found(request: Request) -> Response:
    resp = render_page(
        request, "notfound.html", "Page not found", "", fab=False, path=request.url.path
    )
    resp.status_code = 404
    return resp


def register_error_handlers(app: Veloce) -> None:
    @app.exception_handler(RequestValidationError)
    async def _framework_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(framework_validation_payload(exc), status_code=422)

    # Veloce picks the handler of the nearest class in the MRO, so the security handlers below
    # win over this one for their own classes.
    @app.exception_handler(NotesMCPError)
    async def _domain_error(request: Request, exc: NotesMCPError) -> JSONResponse:
        cls = type(exc)
        if cls.status >= 500:
            logger.error("domain_error", extra={"code": cls.code, "details": exc.details()})
        return JSONResponse(_payload(cls.code, str(exc), exc.details()), status_code=cls.status)

    @app.exception_handler(HTTPException)
    async def _framework_error(request: Request, exc: HTTPException) -> Response:
        # A mistyped page address in a browser gets a page in the app shell; programs keep the JSON.
        if exc.status_code == 404 and _wants_page(request):
            return _page_not_found(request)
        return JSONResponse(
            framework_error_payload(exc),
            status_code=exc.status_code,
            headers=dict(exc.headers or {}),
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        # The documented error shape even for a bug; the cause is logged, never sent.
        rid = request.state.get("request_id")
        logger.exception("unhandled_error", extra={"path": request.url.path, "request_id": rid})
        return JSONResponse(
            _payload("internal", "internal error", {"request_id": str(rid) if rid else None}),
            status_code=500,
        )

    @app.exception_handler(ScopeError)
    async def _scope_denied(request: Request, exc: ScopeError) -> JSONResponse:
        await _log_refusal(request, exc)
        return JSONResponse(_payload(exc.code, str(exc), exc.details()), status_code=exc.status)

    @app.exception_handler(Forbidden)
    async def _fb(request: Request, exc: Forbidden) -> Response:
        return forbidden_response(exc)

    @app.exception_handler(SessionExpired)
    async def _se(request: Request, exc: SessionExpired) -> Response:
        return session_expired_response(exc)

    @app.exception_handler(DatabaseBusyError)
    async def _database_busy(request: Request, exc: DatabaseBusyError) -> JSONResponse:
        return JSONResponse(
            _payload(exc.code, str(exc), exc.details()),
            status_code=exc.status,
            headers={"Retry-After": str(exc.retry_after)},
        )

    @app.exception_handler(RateLimitedError)
    async def _domain_rate_limited(request: Request, exc: RateLimitedError) -> JSONResponse:
        return JSONResponse(
            _payload(exc.code, str(exc), exc.details()),
            status_code=exc.status,
            headers={"Retry-After": str(exc.retry_after)},
        )

    @app.exception_handler(TooManyRequests)
    async def _rate_limited(request: Request, exc: TooManyRequests) -> JSONResponse:
        # The limiter adds Retry-After itself; the body names it too so an MCP caller sees it.
        retry_after = (exc.headers or {}).get("Retry-After")
        return JSONResponse(
            _payload(
                "rate_limited",
                "Too many requests from this client; wait and retry.",
                {"retry_after": int(retry_after)} if retry_after else {},
            ),
            status_code=429,
        )
