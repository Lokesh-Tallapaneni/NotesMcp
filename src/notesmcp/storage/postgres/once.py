"""One read from a Postgres database, for code that runs without the server."""

from __future__ import annotations

from typing import LiteralString

import psycopg


def read_column(dsn: str, query: LiteralString, *, connect_timeout: int) -> list[str]:
    """The first column of ``query`` as text, over a connection of its own."""
    with psycopg.connect(dsn, connect_timeout=connect_timeout) as conn:
        return [str(row[0]) for row in conn.execute(query)]


__all__ = ["read_column"]
