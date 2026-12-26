"""One read from a Postgres database, for code that runs without the server."""

from __future__ import annotations

from typing import LiteralString

import psycopg


def read_column(dsn: str, query: LiteralString, *, connect_timeout: int) -> list[str]:
    """The first column of ``query`` as text, over a connection of its own. A lock held by another
    session ends it like a server that does not answer: neither may hold up the caller."""
    with psycopg.connect(dsn, connect_timeout=connect_timeout) as conn:
        limit = f"{connect_timeout}s"
        conn.execute("SELECT set_config('statement_timeout', %s, false)", (limit,))
        return [str(row[0]) for row in conn.execute(query)]


__all__ = ["read_column"]
