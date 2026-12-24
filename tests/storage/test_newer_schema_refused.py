"""A database a newer NotesMCP upgraded is refused at open, before this binary changes it."""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from notesmcp.core.errors import ConfigError
from tests.databases import ON_POSTGRES, make_cache, postgres_database_for

pytestmark = pytest.mark.skipif(
    not ON_POSTGRES, reason="Postgres reinstalls its SQL functions when it opens a database"
)


async def test_a_newer_database_keeps_its_functions_when_refused(tmp_path: Path) -> None:
    """The refusal used to come after the bundled functions were reinstalled, so an older
    binary replaced the newer julianday (and its indexes' meaning) before saying no."""
    path = tmp_path / "newer.db"
    cache = make_cache(path)
    await cache.open()
    await cache.migrate()
    await cache._db.execute("INSERT INTO _schema_version VALUES (99999, '2027-01-01T00:00:00Z')")
    await cache._db.execute(
        "CREATE OR REPLACE FUNCTION julianday(value text) RETURNS double precision "
        "LANGUAGE sql IMMUTABLE AS $$ SELECT 42.0::double precision $$"
    )
    await cache.close()
    again = make_cache(path)
    with pytest.raises(ConfigError, match="schema version 99999, newer than this NotesMCP"):
        await again.open()
    async with await psycopg.AsyncConnection.connect(postgres_database_for(path)) as conn:
        row = await (await conn.execute("SELECT notesmcp.julianday('2026-01-01')")).fetchone()
    assert row is not None and row[0] == 42.0
