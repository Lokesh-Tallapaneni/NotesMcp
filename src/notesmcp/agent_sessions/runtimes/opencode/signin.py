"""The API keys the person saved with ``opencode auth login``, for an agent's own OpenCode.

An agent's OpenCode has its own database (see isolation.py), so it does not see the person's
sign-ins. Their keys are read at each start and handed over in memory; no copy is written.
Browser sign-ins (OAuth) are not shared: refreshing one can end the person's own session.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _database() -> Path:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "opencode"
    return data / (os.environ.get("OPENCODE_DB") or "opencode.db")


def _read_only(path: Path) -> str:
    """An address that changes nothing in the person's folder. A plain read-only connection still
    leaves ``-wal`` and ``-shm`` files there, so with no changes waiting in a ``-wal`` file the
    database is read as a file that nobody writes."""
    waiting = path.with_name(path.name + "-wal")
    quiet = not waiting.is_file() or waiting.stat().st_size == 0
    return f"{path.as_uri()}?mode=ro" + ("&immutable=1" if quiet else "")


def saved_providers() -> dict[str, Any] | None:
    """Provider settings carrying the key OpenCode itself would use for each provider; None when
    its database cannot be read just now, which does not mean the person signed out."""
    path = _database()
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(_read_only(path), uri=True, timeout=5)) as db:
            # OpenCode's own order (2.4.5): the first of a provider's sign-ins is the one in use,
            # also in an upgraded database, where none is marked active.
            rows = db.execute(
                "SELECT integration_id, value FROM credential WHERE integration_id IS NOT NULL "
                "ORDER BY active DESC, time_created DESC, id DESC"
            ).fetchall()
    except (OSError, sqlite3.Error):
        logger.warning("opencode_sign_ins_unreadable", exc_info=True)
        return None
    in_use: dict[str, object] = {}
    for integration, value in rows:
        in_use.setdefault(str(integration), value)
    providers = {}
    for integration, value in in_use.items():
        try:
            credential = json.loads(str(value))
        except ValueError:
            credential = None
        if isinstance(credential, dict) and credential.get("type") == "key":
            extra = credential.get("metadata")  # an account or resource name the provider needs
            settings = {**(extra if isinstance(extra, dict) else {}), "apiKey": credential["key"]}
            providers[integration] = {"settings": settings}
        else:
            logger.info("opencode_sign_in_not_shared", extra={"integration": integration})
    return providers


__all__ = ["saved_providers"]
