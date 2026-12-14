"""Postgres's exceptions as ``core/errors`` types, the same map the SQLite driver uses."""

from __future__ import annotations

from psycopg import errors as pg

from notesmcp.core.errors import AdapterError, ConflictError, NotesMCPError, ValidationError


def translate(exc: Exception, *, backend: str) -> NotesMCPError:
    """A unique clash or trigger refusal is a conflict, bad input invalid, the rest the store."""
    diag = getattr(exc, "diag", None)
    column = getattr(diag, "column_name", None)
    message = (getattr(diag, "message_primary", None) or str(exc)).strip()
    if isinstance(exc, pg.UniqueViolation | pg.RaiseException):
        return ConflictError(message)
    if isinstance(exc, pg.ForeignKeyViolation):
        return ValidationError(field="reference", reason=message)
    if isinstance(exc, pg.CheckViolation | pg.NotNullViolation):
        return ValidationError(field=column or _constraint(diag), reason=message)
    if isinstance(exc, pg.InvalidTextRepresentation | pg.InvalidParameterValue):
        return ValidationError(field=column or "value", reason=message)
    return AdapterError(backend=backend, message=message)


def _constraint(diag: object) -> str:
    return str(getattr(diag, "constraint_name", None) or "value")


__all__ = ["translate"]
