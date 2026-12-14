"""Two servers on one Postgres database would each believe they hold the only write lock."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.errors import ConfigError
from tests.databases import fresh_postgres_dsn


async def test_a_second_server_on_the_same_database_is_refused(postgres_container: Any) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    first = PostgresDatabase(dsn)
    await first.open()
    try:
        second = PostgresDatabase(dsn)
        with pytest.raises(ConfigError, match="another NotesMCP server is using this database"):
            await second.open()
        assert not second.is_open, "a refused open leaves no connection behind"
    finally:
        await first.close()
    again = PostgresDatabase(dsn)
    await again.open()
    await again.close()


async def test_a_dropped_writer_reconnects_and_keeps_the_lock(postgres_container: Any) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    db = PostgresDatabase(dsn)
    await db.open()
    try:
        await db.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        # The server ends every other session, as a scale-to-zero host does after idling.
        await db.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )
        db.mark_idle_for_test()
        async with db.transaction() as tx:
            await tx.execute("INSERT INTO t (id) VALUES ('after')")
        async with db.reading():
            assert [r["id"] for r in await db.fetch_all("SELECT id FROM t")] == ["after"]
        other = PostgresDatabase(dsn)
        with pytest.raises(ConfigError, match="another NotesMCP server"):
            await other.open()
    finally:
        await db.close()
