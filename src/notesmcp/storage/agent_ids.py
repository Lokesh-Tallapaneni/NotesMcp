"""The managed agents one database knows, read without opening it for the server.

The uninstaller asks after the server has stopped: two installations can share an ``agents``
folder, and only the database says whose a folder in it is.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from typing import Final

from notesmcp.storage.url import DatabaseUrl

logger = logging.getLogger(__name__)

_IDS: Final = "SELECT id FROM managed_agents"
_CONNECT_S: Final = 5


def read_agent_ids(url: DatabaseUrl) -> frozenset[str] | None:
    """Every agent's id, or None when the database cannot say."""
    try:
        if url.path is not None:
            address = f"{url.path.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(address, uri=True, timeout=_CONNECT_S)) as db:
                return frozenset(str(row[0]) for row in db.execute(_IDS))
        if url.dsn is None:
            return None
        # An optional extra, needed only for a Postgres database.
        from notesmcp.storage.postgres.once import read_column

        return frozenset(read_column(url.dsn, _IDS, connect_timeout=_CONNECT_S))
    except Exception as e:  # no driver, no server, no table: whatever it is, nothing is known
        # The type only: a Postgres error can repeat the connection's details.
        logger.warning("agent_ids_unreadable", extra={"error": type(e).__name__})
        return None


__all__ = ["read_agent_ids"]
