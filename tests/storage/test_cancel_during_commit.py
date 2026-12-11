"""A client that disconnects while COMMIT runs must not leave the writer inside a transaction."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from tests.databases import fresh_postgres_dsn

# A deferred trigger runs at COMMIT, so COMMIT itself takes a moment we can cancel inside.
_SLOW_COMMIT = """
CREATE TABLE t (id TEXT PRIMARY KEY);
CREATE FUNCTION slow_commit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM pg_sleep(0.4); RETURN NULL; END $$;
CREATE CONSTRAINT TRIGGER t_slow AFTER INSERT ON t DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION slow_commit();
"""


async def test_cancelling_during_commit_finishes_the_commit(postgres_container: Any) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    db = PostgresDatabase(await fresh_postgres_dsn(postgres_container))
    await db.open()
    try:
        await db.run_script(_SLOW_COMMIT)
        inserted = asyncio.Event()

        async def write() -> None:
            async with db.transaction() as tx:
                await tx.execute("INSERT INTO t (id) VALUES ('kept')")
                inserted.set()

        task = asyncio.create_task(write())
        await inserted.wait()
        await asyncio.sleep(0.1)  # COMMIT is now running the slow trigger
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        assert not db.in_transaction()
        async with asyncio.timeout(3), db.transaction() as tx:
            await tx.execute("INSERT INTO t (id) VALUES ('next')")
        rows = await db.fetch_all("SELECT id FROM t ORDER BY id")
        assert [r["id"] for r in rows] == ["kept", "next"], "the cancelled COMMIT still landed"
    finally:
        await db.close()
