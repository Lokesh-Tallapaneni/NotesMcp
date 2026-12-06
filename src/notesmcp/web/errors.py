from __future__ import annotations

import logging
import re
from typing import Any

from veloce import JSONResponse, Request, Response, Veloce
from veloce.exceptions import TooManyRequests

from notesmcp.core.errors import NotesMCPError
from notesmcp.security.errors import Forbidden, SessionExpired
from notesmcp.security.middleware import forbidden_response, session_expired_response
from notesmcp.security.scope import ScopeError
from notesmcp.services import changes
from notesmcp.services.guards import UnknownSourceError
from notesmcp.web import state as app_state

logger = logging.getLogger(__name__)


def _payload(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details or {}}


_REFUSED_VERBS = {
    "attachments": "add_attachment",
}
_ITEM_PATH = re.compile(r"^/api/v1/items/([^/]+)(?:/([^/]+))?/?$")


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


def register_error_handlers(app: Veloce) -> None:
    # Veloce picks the handler of the nearest class in the MRO, so the security handlers below
    # win over this one for their own classes.
    @app.exception_handler(NotesMCPError)
    async def _domain_error(request: Request, exc: NotesMCPError) -> JSONResponse:
        cls = type(exc)
        if not hasattr(cls, "status"):
            logger.exception("domain_error_without_status")
            return JSONResponse({"detail": "Internal Server Error"}, status_code=500)
        if cls.status >= 500:
            logger.error("domain_error", extra={"code": cls.code, **exc.details()})
        return JSONResponse(_payload(cls.code, str(exc), exc.details()), status_code=cls.status)

    @app.exception_handler(ScopeError)
    async def _scope_denied(request: Request, exc: ScopeError) -> JSONResponse:
        await _log_refusal(request, exc)
        return JSONResponse(
            _payload("insufficient_scope", str(exc), exc.details()),
            status_code=403,
        )

    @app.exception_handler(Forbidden)
    async def _fb(request: Request, exc: Forbidden) -> Response:
        return forbidden_response(exc)

    @app.exception_handler(SessionExpired)
    async def _se(request: Request, exc: SessionExpired) -> Response:
        return session_expired_response(exc)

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

    @app.exception_handler(UnknownSourceError)
    async def _us(request: Request, exc: UnknownSourceError) -> JSONResponse:
        return JSONResponse(_payload("unknown_source", str(exc)), status_code=404)
