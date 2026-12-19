"""The answers a driver gives for a failed statement, the same words on every backend.

The driver's own text names tables, columns and constraints and differs between SQLite and
Postgres, so it is logged here on the server and never sent to a client.
"""

from __future__ import annotations

import logging

from notesmcp.core.errors import (
    AdapterError,
    ConflictError,
    DatabaseBusyError,
    NotesMCPError,
    ValidationError,
)

logger = logging.getLogger(__name__)

DUPLICATE = "This would duplicate something that already exists."
MISSING_REFERENCE = "names something that does not exist"
REQUIRED = "is required"
NOT_ALLOWED = "is not an allowed value"
NOT_VALID = "is not a valid value"
STORE_FAILED = "The database could not complete this request."


def duplicate(raw: str, *, backend: str) -> NotesMCPError:
    _log_refused(raw, backend=backend)
    return ConflictError(DUPLICATE)


def invalid(field: str, reason: str, raw: str, *, backend: str) -> NotesMCPError:
    _log_refused(raw, backend=backend)
    return ValidationError(field=field, reason=reason)


BUSY = "The database is busy with another NotesMCP process; try again in a moment."


def busy(raw: str, *, backend: str) -> NotesMCPError:
    logger.warning("storage_busy", extra={"backend": backend, "detail": raw})
    return DatabaseBusyError(backend=backend, message=BUSY, driver_detail=raw)


def store_failed(raw: str, *, backend: str) -> NotesMCPError:
    logger.error("storage_failed", extra={"backend": backend, "detail": raw})
    return AdapterError(backend=backend, message=STORE_FAILED, driver_detail=raw)


def _log_refused(raw: str, *, backend: str) -> None:
    logger.info("storage_refused_write", extra={"backend": backend, "detail": raw})


__all__ = [
    "BUSY",
    "DUPLICATE",
    "MISSING_REFERENCE",
    "NOT_ALLOWED",
    "NOT_VALID",
    "REQUIRED",
    "STORE_FAILED",
    "busy",
    "duplicate",
    "invalid",
    "store_failed",
]
