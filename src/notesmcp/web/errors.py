from __future__ import annotations

import logging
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


def register_error_handlers(app: Veloce) -> None:
    @app.exception_handler(NotFoundError)
    async def _nf(request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(_payload("not_found", str(exc)), status_code=404)

    @app.exception_handler(ValidationError)
    async def _ve(request: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(
            _payload("validation", str(exc), {"field": exc.field, "reason": exc.reason}),
            status_code=422,
        )

    @app.exception_handler(ScopeError)
    async def _scope_denied(request: Request, exc: ScopeError) -> JSONResponse:
        return JSONResponse(
            _payload("insufficient_scope", str(exc), {"needed": exc.needed, "actual": exc.actual}),
            status_code=403,
        )

    @app.exception_handler(ConflictError)
    async def _ce(request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(_payload("conflict", str(exc)), status_code=409)

    @app.exception_handler(CycleError)
    async def _cy(request: Request, exc: CycleError) -> JSONResponse:
        return JSONResponse(_payload("cycle_detected", str(exc)), status_code=409)

    @app.exception_handler(BlockedByDependenciesError)
    async def _bd(request: Request, exc: BlockedByDependenciesError) -> JSONResponse:
        return JSONResponse(
            _payload(
                "blocked_by_dependencies",
                str(exc),
                {"blocker_ids": list(exc.blocker_ids)},
            ),
            status_code=409,
        )

    @app.exception_handler(AdapterError)
    async def _ae(request: Request, exc: AdapterError) -> JSONResponse:
        logger.error("adapter error", extra={"backend": exc.backend})
        return JSONResponse(
            _payload("adapter_error", str(exc), {"backend": exc.backend}),
            status_code=503,
        )

    @app.exception_handler(ReadOnlyError)
    async def _ro(request: Request, exc: ReadOnlyError) -> JSONResponse:
        return JSONResponse(
            _payload("read_only", str(exc), {"source": exc.source, "item_id": exc.item_id}),
            status_code=400,
        )

    @app.exception_handler(NotConfiguredError)
    async def _nc(request: Request, exc: NotConfiguredError) -> JSONResponse:
        return JSONResponse(
            _payload("source_not_configured", str(exc), {"source": exc.source}),
            status_code=400,
        )

    @app.exception_handler(Forbidden)
    async def _fb(request: Request, exc: Forbidden) -> Response:
        return forbidden_response(exc)

    @app.exception_handler(SessionExpired)
    async def _se(request: Request, exc: SessionExpired) -> Response:
        return session_expired_response(exc)

    @app.exception_handler(NotAggregatorError)
    async def _na(request: Request, exc: NotAggregatorError) -> JSONResponse:
        return JSONResponse({"code": "not_aggregator", "message": str(exc)}, status_code=400)

    @app.exception_handler(UnknownSourceError)
    async def _us(request: Request, exc: UnknownSourceError) -> JSONResponse:
        return JSONResponse({"code": "unknown_source", "message": str(exc)}, status_code=404)
