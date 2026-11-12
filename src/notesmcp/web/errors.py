from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from veloce import JSONResponse, Request, Response, Veloce

from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    NotConfiguredError,
    NotFoundError,
    ReadOnlyError,
    ValidationError,
)
from notesmcp.security.errors import Forbidden, SessionExpired
from notesmcp.security.middleware import forbidden_response, session_expired_response
from notesmcp.security.scope import ScopeError
from notesmcp.web.guards import NotAggregatorError, UnknownSourceError

logger = logging.getLogger(__name__)


def _payload(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details or {}}


def _adapter_details(exc: AdapterError) -> dict[str, Any]:
    logger.error("adapter error", extra={"backend": exc.backend})
    return {"backend": exc.backend}


# Every domain error served over HTTP: its code and status live on the class, only the optional
# ``details`` payload differs.
_DOMAIN_ERRORS: tuple[tuple[type[Any], Callable[[Any], dict[str, Any]]], ...] = (
    (NotFoundError, lambda exc: {}),
    (ValidationError, lambda exc: {"field": exc.field, "reason": exc.reason}),
    (ConflictError, lambda exc: {}),
    (CycleError, lambda exc: {}),
    (BlockedByDependenciesError, lambda exc: {"blocker_ids": list(exc.blocker_ids)}),
    (AdapterError, _adapter_details),
    (ReadOnlyError, lambda exc: {"source": exc.source, "item_id": exc.item_id}),
    (NotConfiguredError, lambda exc: {"source": exc.source}),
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

    @app.exception_handler(UnknownSourceError)
    async def _us(request: Request, exc: UnknownSourceError) -> JSONResponse:
        return JSONResponse(_payload("unknown_source", str(exc)), status_code=404)
