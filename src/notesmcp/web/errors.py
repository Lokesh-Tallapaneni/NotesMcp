from __future__ import annotations

import logging
from typing import Any

from veloce import JSONResponse, Request, Veloce

from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    NotFoundError,
    ValidationError,
)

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
