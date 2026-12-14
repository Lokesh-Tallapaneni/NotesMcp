"""SQLite's exceptions as ``core/errors`` types, so callers never see ``sqlite3``."""

from __future__ import annotations

import sqlite3

from notesmcp.core.errors import AdapterError, ConflictError, NotesMCPError, ValidationError


def translate(exc: sqlite3.Error, *, backend: str) -> NotesMCPError:
    """A unique clash is a conflict, a broken reference or rule bad input, the rest the store.

    A trigger's ``RAISE(ABORT, ...)`` refuses the write the way a unique clash does: a conflict.
    """
    message = str(exc)
    if isinstance(exc, sqlite3.IntegrityError):
        if message.startswith("FOREIGN KEY"):
            return ValidationError(field="reference", reason=message)
        if message.startswith(("CHECK constraint failed", "NOT NULL constraint failed")):
            return ValidationError(field=_constraint_field(message), reason=message)
        return ConflictError(message)
    return AdapterError(backend=backend, message=message)


def _constraint_field(message: str) -> str:
    # "NOT NULL constraint failed: child.parent_id" names the column; a CHECK names the table.
    _, _, detail = message.partition(": ")
    return detail.rsplit(".", 1)[-1] if detail else "value"


__all__ = ["translate"]
