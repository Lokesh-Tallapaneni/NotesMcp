"""The managed agents one database knows, read without opening it for the server.

The uninstaller asks after the server has stopped: two installations can share an ``agents``
folder, and only the database says whose a folder in it is.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Final

from notesmcp.storage.url import DatabaseUrl, describe

logger = logging.getLogger(__name__)

_IDS: Final = "SELECT id FROM managed_agents"
_CONNECT_S: Final = 5
# In each agent's folder: which database's server ran the agent last.
OWNER_FILE: Final = "database"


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


def database_mark(url: DatabaseUrl) -> str:
    """Names a database without saying where it is. A copy has the same agents but another mark."""
    where = os.path.normcase(url.path.resolve()) if url.path is not None else describe(url)
    return hashlib.sha256(where.encode()).hexdigest()


def claim_folder(folder: Path, mark: str) -> None:
    """Say in an agent's folder that the database ``mark`` names runs this agent now; an empty
    mark (a server that did not say which it is) claims nothing."""
    if mark and read_claim(folder) != mark:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / OWNER_FILE).write_text(mark, encoding="utf-8")


def read_claim(folder: Path) -> str | None:
    try:
        return (folder / OWNER_FILE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


__all__ = ["OWNER_FILE", "claim_folder", "database_mark", "read_agent_ids", "read_claim"]
