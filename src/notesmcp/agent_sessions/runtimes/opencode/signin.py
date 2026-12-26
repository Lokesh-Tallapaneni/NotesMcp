"""The API keys the person saved with ``opencode auth login``, for an agent's own OpenCode.

An agent's OpenCode has its own database (see isolation.py), so it does not see the person's
sign-ins. Keys are copied at each start. Browser sign-ins (OAuth) are not: refreshing a copy can
end the person's own session.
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


def saved_keys() -> list[dict[str, Any]]:
    """Each active key as the body of ``POST /api/credential``; the database is only read."""
    path = _database()
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)) as db:
            rows = db.execute(
                "SELECT integration_id, label, value FROM credential WHERE active = 1"
            ).fetchall()
    except sqlite3.Error:
        logger.warning("opencode_sign_ins_unreadable", exc_info=True)
        return []
    keys = []
    for integration, label, value in rows:
        try:
            credential = json.loads(value)
        except ValueError:
            credential = None
        if isinstance(credential, dict) and credential.get("type") == "key":
            keys.append({"integrationID": integration, "label": label, "value": credential})
        else:
            logger.info("opencode_sign_in_not_copied", extra={"integration": integration})
    return keys


__all__ = ["saved_keys"]
