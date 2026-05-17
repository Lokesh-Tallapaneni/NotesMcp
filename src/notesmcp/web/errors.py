from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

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


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(NotFoundError)
    async def _nf(_: Request, e: NotFoundError) -> JSONResponse:
        return JSONResponse(_payload("not_found", str(e)), status_code=404)

    @app.exception_handler(ValidationError)
    async def _ve(_: Request, e: ValidationError) -> JSONResponse:
        return JSONResponse(
            _payload("validation", str(e), {"field": e.field, "reason": e.reason}),
            status_code=422,
        )

    @app.exception_handler(ConflictError)
    async def _ce(_: Request, e: ConflictError) -> JSONResponse:
        return JSONResponse(_payload("conflict", str(e)), status_code=409)

    @app.exception_handler(CycleError)
    async def _cy(_: Request, e: CycleError) -> JSONResponse:
        return JSONResponse(_payload("cycle_detected", str(e)), status_code=409)

    @app.exception_handler(BlockedByDependenciesError)
    async def _bd(_: Request, e: BlockedByDependenciesError) -> JSONResponse:
        return JSONResponse(
            _payload(
                "blocked_by_dependencies",
                str(e),
                {"blocker_ids": list(e.blocker_ids)},
            ),
            status_code=409,
        )

    @app.exception_handler(AdapterError)
    async def _ae(_: Request, e: AdapterError) -> JSONResponse:
        logger.error("adapter error", extra={"backend": e.backend})
        return JSONResponse(
            _payload("adapter_error", str(e), {"backend": e.backend}),
            status_code=503,
        )
