"""SQL functions SQLite lacks, registered on every connection (Postgres defines them in SQL)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import aiosqlite

logger = logging.getLogger(__name__)


def _local_strftime(value: str | None, fmt: str, zone: str) -> str | None:
    """SQL ``local_strftime(ts, fmt, zone)``: ``ts`` formatted in IANA ``zone``.

    SQLite's own date functions only know UTC and fixed offsets, which puts items in the wrong
    day, week or month for any other zone (and on DST days). A malformed ``ts`` gives NULL, so one
    bad stored value cannot fail a whole summary.
    """
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        logger.debug("local_strftime_unparseable", extra={"value": value[:40]})
        return None
    aware = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return aware.astimezone(ZoneInfo(zone)).strftime(fmt)


def _unicode_lower(value: str | None) -> str | None:
    """SQL ``ulower(text)``: lower-cased in every script (SQLite's ``lower`` is ASCII only)."""
    return None if value is None else value.lower()


async def register_functions(conn: aiosqlite.Connection) -> None:
    """Make ``local_strftime`` and ``ulower`` available to queries on ``conn``."""
    await conn.create_function("local_strftime", 3, _local_strftime, deterministic=True)
    await conn.create_function("ulower", 1, _unicode_lower, deterministic=True)


__all__ = ["register_functions"]
