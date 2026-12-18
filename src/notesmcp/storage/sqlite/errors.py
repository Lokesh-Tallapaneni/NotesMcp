"""SQLite's exceptions as ``core/errors`` types, so callers never see ``sqlite3``."""

from __future__ import annotations

import sqlite3

from notesmcp.core.errors import ConflictError, NotesMCPError
from notesmcp.storage.errors import (
    MISSING_REFERENCE,
    NOT_ALLOWED,
    REQUIRED,
    duplicate,
    invalid,
    store_failed,
)


def translate(exc: sqlite3.Error, *, backend: str) -> NotesMCPError:
    """A unique clash is a conflict, a broken reference or rule bad input, the rest the store.

    A trigger's ``RAISE(ABORT, ...)`` refuses the write with its author's words: a conflict.
    """
    raw = str(exc)
    if not isinstance(exc, sqlite3.IntegrityError):
        return store_failed(raw, backend=backend)
    if raw.startswith("FOREIGN KEY"):
        return invalid("reference", MISSING_REFERENCE, raw, backend=backend)
    if raw.startswith("NOT NULL constraint failed"):
        return invalid(_column(raw), REQUIRED, raw, backend=backend)
    if raw.startswith("CHECK constraint failed"):
        return invalid("value", NOT_ALLOWED, raw, backend=backend)
    if raw.startswith("UNIQUE constraint failed"):
        return duplicate(raw, backend=backend)
    return ConflictError(raw)


def _column(raw: str) -> str:
    # "NOT NULL constraint failed: child.parent_id" names the column.
    _, _, detail = raw.partition(": ")
    return detail.rsplit(".", 1)[-1] if detail else "value"


__all__ = ["translate"]
