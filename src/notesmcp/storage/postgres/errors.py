"""Postgres's exceptions as ``core/errors`` types, the same answers the SQLite driver gives."""

from __future__ import annotations

from psycopg import errors as pg

from notesmcp.core.errors import ConflictError, NotesMCPError
from notesmcp.storage.errors import (
    MISSING_REFERENCE,
    NOT_ALLOWED,
    NOT_VALID,
    REQUIRED,
    duplicate,
    invalid,
    store_failed,
)


def translate(exc: Exception, *, backend: str) -> NotesMCPError:
    """A unique clash or trigger refusal is a conflict, bad input invalid, the rest the store."""
    diag = getattr(exc, "diag", None)
    column = getattr(diag, "column_name", None)
    raw = (getattr(diag, "message_primary", None) or str(exc)).strip()
    if isinstance(exc, pg.UniqueViolation):
        return duplicate(raw, backend=backend)
    if isinstance(exc, pg.RaiseException):
        # A trigger's RAISE EXCEPTION refuses the write with its author's words.
        return ConflictError(raw)
    if isinstance(exc, pg.ForeignKeyViolation):
        return invalid("reference", MISSING_REFERENCE, raw, backend=backend)
    if isinstance(exc, pg.NotNullViolation):
        return invalid(column or "value", REQUIRED, raw, backend=backend)
    if isinstance(exc, pg.CheckViolation):
        return invalid("value", NOT_ALLOWED, raw, backend=backend)
    if isinstance(exc, pg.InvalidTextRepresentation | pg.InvalidParameterValue):
        return invalid(column or "value", NOT_VALID, raw, backend=backend)
    return store_failed(raw, backend=backend)


__all__ = ["translate"]
