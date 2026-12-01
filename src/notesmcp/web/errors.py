from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from veloce import JSONResponse, Request, Response, Veloce
from veloce.exceptions import TooManyRequests

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import (
    AdapterError,
    AlreadyReviewedError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    HeldByRuleError,
    NotConfiguredError,
    NotFoundError,
    ReadOnlyError,
    RecordValidationError,
    ReviewNotAllowedError,
    StaleWriteError,
    ValidationError,
)
from notesmcp.security.errors import Forbidden, SessionExpired
from notesmcp.security.middleware import forbidden_response, session_expired_response
from notesmcp.security.scope import ScopeError, is_agent
from notesmcp.services.guards import NotAggregatorError, UnknownSourceError
from notesmcp.web import state as app_state

logger = logging.getLogger(__name__)


def _payload(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details or {}}


_REFUSED_VERBS = {
    "done": "mark_done",
    "undone": "mark_undone",
    "archive": "archive_item",
    "restore": "restore_item",
    "snooze": "snooze",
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
    if not isinstance(service, AggregatorService):
        return
    try:
        if await service.cache.get_item_row(item_id) is None:
            return  # a refusal on an id that does not exist would only pad the change log
        await service.cache.record_item_change(
            item_id=item_id,
            op=f"refused:{op}:{exc.needed}",
            actor_prefix=actor.prefix,
            actor_label=actor.label,
            request_id=str(rid) if (rid := request.state.get("request_id")) else None,
            by_agent=is_agent(actor),
        )
    except Exception:
        logger.exception("refusal_log_failed", extra={"item_id": item_id})


def _adapter_details(exc: AdapterError) -> dict[str, Any]:
    logger.error("adapter error", extra={"backend": exc.backend})
    return {"backend": exc.backend}


# Every domain error served over HTTP: its code and status live on the class, only the optional
# ``details`` payload differs.
_DOMAIN_ERRORS: tuple[tuple[type[Any], Callable[[Any], dict[str, Any]]], ...] = (
    (NotFoundError, lambda exc: {}),
    (RecordValidationError, lambda exc: {"errors": list(exc.errors)}),
    (ValidationError, lambda exc: {"field": exc.field, "reason": exc.reason}),
    (ConflictError, lambda exc: {}),
    (
        StaleWriteError,
        lambda exc: {"item_id": exc.item_id, "current_updated_at": exc.current_updated_at},
    ),
    (AlreadyReviewedError, lambda exc: {}),
    (CycleError, lambda exc: {}),
    (BlockedByDependenciesError, lambda exc: {"blocker_ids": list(exc.blocker_ids)}),
    (AdapterError, _adapter_details),
    (ReadOnlyError, lambda exc: {"source": exc.source, "item_id": exc.item_id}),
    (NotConfiguredError, lambda exc: {"source": exc.source}),
    (HeldByRuleError, lambda exc: {"rule": exc.rule}),
    (ReviewNotAllowedError, lambda exc: {}),
)


def register_error_handlers(app: Veloce) -> None:
    def register(cls: type[Any], details: Callable[[Any], dict[str, Any]] = lambda exc: {}) -> None:
        async def handler(request: Request, exc: Any) -> JSONResponse:
            return JSONResponse(_payload(cls.code, str(exc), details(exc)), status_code=cls.status)

        app.exception_handler(cls)(handler)

    for cls, details in _DOMAIN_ERRORS:
        register(cls, details)

    @app.exception_handler(ScopeError)
    async def _scope_denied(request: Request, exc: ScopeError) -> JSONResponse:
        await _log_refusal(request, exc)
        return JSONResponse(
            _payload("insufficient_scope", str(exc), {"needed": exc.needed, "actual": exc.actual}),
            status_code=403,
        )

    @app.exception_handler(Forbidden)
    async def _fb(request: Request, exc: Forbidden) -> Response:
        return forbidden_response(exc)

    @app.exception_handler(SessionExpired)
    async def _se(request: Request, exc: SessionExpired) -> Response:
        return session_expired_response(exc)

    @app.exception_handler(NotAggregatorError)
    async def _na(request: Request, exc: NotAggregatorError) -> JSONResponse:
        return JSONResponse(_payload("not_aggregator", str(exc)), status_code=400)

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
