"""One read from a Postgres database, for code that runs without the server."""

from __future__ import annotations

from typing import LiteralString

import psycopg

from notesmcp.storage.postgres.driver import SCHEMA


def read_column(dsn: str, query: LiteralString, *, connect_timeout: int) -> list[str]:
    """The first column of ``query`` as text, over a connection of its own. A lock held by another
    session ends it like a server that does not answer, also one whose host goes silent once
    connected: none may hold up the caller."""
    with psycopg.connect(
        dsn,
        connect_timeout=connect_timeout,
        keepalives=1,
        keepalives_idle=connect_timeout,
        keepalives_interval=1,
        keepalives_count=3,
        tcp_user_timeout=connect_timeout * 1000,
    ) as conn:
        conn.execute(f"SET search_path = {SCHEMA}")
        limit = f"{connect_timeout}s"
        conn.execute("SELECT set_config('statement_timeout', %s, false)", (limit,))
        return [str(row[0]) for row in conn.execute(query)]


__all__ = ["read_column"]
