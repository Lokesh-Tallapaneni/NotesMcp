"""Two servers on one Postgres database would each believe they hold the only write lock.

A host that starts the new instance before it stops the old one (Render) needs the old server
to hand the database over instead: both opt in with ``handoff_wait_s``.
"""

from __future__ import annotations

import asyncio
import contextvars
from typing import Any

import psycopg
import pytest

from notesmcp.core.errors import ConfigError, DatabaseBusyError
from tests.databases import fresh_postgres_dsn

# Long enough for the holder's poll to see the request, short enough to keep the tests quick.
_WAIT_S = 20


async def _wait_until(check: Any, *, timeout: float = 10.0) -> None:
    async def poll() -> None:
        while not check():
            await asyncio.sleep(0.05)

    await asyncio.wait_for(poll(), timeout)


async def _write(db: Any, value: str) -> None:
    async with db.transaction() as tx:
        await tx.execute("INSERT INTO t (id) VALUES (?)", (value,))


async def _wait_for_waiter(dsn: str, *, timeout: float = 10.0) -> None:
    """Until a server holds the handoff lock on this database, read from pg_locks."""
    from notesmcp.storage.postgres.driver import _HANDOFF_LOCK

    high, low = (_HANDOFF_LOCK >> 32) & 0xFFFFFFFF, _HANDOFF_LOCK & 0xFFFFFFFF
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:

        async def held() -> None:
            while True:
                cur = await conn.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND "
                    "granted AND classid::bigint = %s AND objid::bigint = %s AND database = "
                    "(SELECT oid FROM pg_database WHERE datname = current_database()))",
                    (high, low),
                )
                row = await cur.fetchone()
                if row and row[0]:
                    return
                await asyncio.sleep(0.05)

        await asyncio.wait_for(held(), timeout)


async def test_a_replacement_takes_over_when_both_servers_allow_a_handoff(
    postgres_container: Any,
) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    old = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    await old.open()
    new = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    try:
        await old.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        await asyncio.wait_for(new.open(), _WAIT_S)
        assert not old.claim_background_work(), "the old server stops its timed work"
        with pytest.raises(DatabaseBusyError, match="handing over"):
            await _write(old, "old")
        with pytest.raises(DatabaseBusyError, match="handing over"):
            old.ensure_accepts_writes()  # what the aggregator asks before a provider write
        await _write(new, "new")
        async with old.reading():
            assert [r["id"] for r in await old.fetch_all("SELECT id FROM t")] == ["new"]
    finally:
        await new.close()
        await old.close()


async def test_a_holder_without_handoff_still_refuses_a_replacement(
    postgres_container: Any,
) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    holder = PostgresDatabase(dsn)
    await holder.open()
    try:
        await holder.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        new = PostgresDatabase(dsn, handoff_wait_s=2)
        with pytest.raises(ConfigError, match="did not hand it over within 2 s"):
            await new.open()
        assert not new.is_open
        await _write(holder, "still mine")
    finally:
        await holder.close()


async def test_the_holder_never_takes_the_database_back_and_asks_to_be_restarted(
    postgres_container: Any,
) -> None:
    """What it holds in memory may be older than what the replacement saved: it stays off the
    database and says so, and a fresh start takes it."""
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    old = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    await old.open()
    try:
        await old.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        new = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
        await asyncio.wait_for(new.open(), _WAIT_S)
        await new.close()  # the new version crashed after starting
        await asyncio.wait_for(old.wait_until_abandoned(), 15)
        assert not old.claim_background_work()
        with pytest.raises(DatabaseBusyError, match="handing over"):
            await _write(old, "back")
        fresh = PostgresDatabase(dsn)  # the host starts the server again
        await fresh.open()
        try:
            await _write(fresh, "restarted")
        finally:
            await fresh.close()
    finally:
        await old.close()


async def test_a_provider_write_already_running_finishes_before_the_handover(
    postgres_container: Any,
) -> None:
    """A provider change and its record land together; new ones wait for the new server."""
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    old = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    await old.open()
    new = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    try:
        await old.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        async with old.claim_write():
            opening = asyncio.create_task(new.open())
            await _wait_until(lambda: old._stepping_down)

            async def another_request() -> None:
                async with old.claim_write():
                    pass

            # Another request, not a write nested in this one: a task with a context of its own.
            with pytest.raises(DatabaseBusyError, match="handing over"):
                await asyncio.create_task(another_request(), context=contextvars.Context())
            await _write(old, "recorded before the handover")
            assert not opening.done(), "the handover waits for the write running"
        await asyncio.wait_for(opening, _WAIT_S)
        assert not old.claim_background_work()
        async with new.reading():
            rows = await new.fetch_all("SELECT id FROM t")
        assert [r["id"] for r in rows] == ["recorded before the handover"]
    finally:
        await new.close()
        await old.close()


async def test_a_waiter_for_another_database_does_not_move_this_one(
    postgres_container: Any,
) -> None:
    """pg_locks lists the whole cluster; advisory locks belong to one database."""
    from notesmcp.storage.postgres.driver import _HANDOFF_LOCK, PostgresDatabase

    mine = await fresh_postgres_dsn(postgres_container)
    other = await fresh_postgres_dsn(postgres_container)
    holder = PostgresDatabase(mine, handoff_wait_s=_WAIT_S)
    await holder.open()
    try:
        await holder.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        async with await psycopg.AsyncConnection.connect(other, autocommit=True) as waiter:
            await waiter.execute("SELECT pg_advisory_lock(%s)", (_HANDOFF_LOCK,))
            await _wait_for_waiter(other)
            seen = holder.handoff_checks
            await _wait_until(lambda: holder.handoff_checks >= seen + 2)  # checks ran meanwhile
            assert holder.claim_background_work()
            await _write(holder, "still mine")
    finally:
        await holder.close()


async def test_a_standby_whose_connection_dropped_still_notices_its_replacement_left(
    postgres_container: Any,
) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    old = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    await old.open()
    try:
        await old.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        new = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
        await asyncio.wait_for(new.open(), _WAIT_S)
        assert old._writer is not None
        standby_pid = old._writer.info.backend_pid
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as admin:
            await admin.execute("SELECT pg_terminate_backend(%s)", (standby_pid,))
        await new.close()  # the replacement went away while the standby had no connection
        await asyncio.wait_for(old.wait_until_abandoned(), 15)
        assert not old.claim_background_work()
    finally:
        await old.close()


async def test_only_one_replacement_may_wait_for_the_database(postgres_container: Any) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    holder = PostgresDatabase(dsn)  # never hands over, so the first replacement keeps waiting
    await holder.open()
    first = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    waiting = asyncio.create_task(first.open())
    try:
        await _wait_for_waiter(dsn)
        second = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
        with pytest.raises(ConfigError, match="already waiting"):
            await second.open()
    finally:
        waiting.cancel()
        with pytest.raises((asyncio.CancelledError, ConfigError)):
            await waiting
        await first.close()
        await holder.close()


async def test_a_reconnect_that_cannot_take_the_lock_back_never_writes_unlocked(
    postgres_container: Any,
) -> None:
    from notesmcp.storage.postgres.driver import _SERVER_LOCK, PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    db = PostgresDatabase(dsn)
    await db.open()
    try:
        await db.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        await db.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as other:
            await other.execute("SELECT pg_advisory_lock(%s)", (_SERVER_LOCK,))
            db.mark_idle_for_test()
            for _ in range(2):  # the second try must not find a writer left without the lock
                with pytest.raises(ConfigError, match="another NotesMCP server"):
                    await _write(db, "unlocked")
    finally:
        await db.close()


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


async def test_a_write_still_running_when_the_drain_ends_keeps_the_database_here(
    postgres_container: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Letting go would leave a provider changed without its record; the deploy fails instead."""
    from notesmcp.storage.postgres import driver
    from notesmcp.storage.postgres.driver import PostgresDatabase

    monkeypatch.setattr(driver, "_DRAIN_S", 0.5)
    dsn = await fresh_postgres_dsn(postgres_container)
    old = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    await old.open()
    try:
        await old.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        async with old.claim_write():
            new = PostgresDatabase(dsn, handoff_wait_s=3)
            with pytest.raises(ConfigError, match="did not hand it over within 3 s"):
                await new.open()
            assert old.claim_background_work()
            await _write(old, "the slow write records its result")
    finally:
        await old.close()


async def test_a_follow_up_a_write_started_holds_the_handover_until_it_ends(
    postgres_container: Any,
) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    old = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    await old.open()
    new = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    release = asyncio.Event()
    try:
        await old.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")

        async def follow_up() -> None:
            await release.wait()
            await _write(old, "follow-up")

        # Started inside a write that has since ended (a request cancelled mid-way).
        async with old.claim_write():
            carried = asyncio.ensure_future(old.claim_write_for(follow_up()))
        opening = asyncio.create_task(new.open())
        await _wait_until(lambda: old._stepping_down)
        assert not opening.done()
        release.set()
        await asyncio.wait_for(carried, 10)
        await asyncio.wait_for(opening, _WAIT_S)
        async with new.reading():
            assert [r["id"] for r in await new.fetch_all("SELECT id FROM t")] == ["follow-up"]
    finally:
        await new.close()
        await old.close()


async def test_an_interrupted_unlock_still_steps_down_and_never_serves_as_owner(
    postgres_container: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unlock went through but its answer was lost (the call raised): the server kept
    serving as owner, and a reconnect could take the lock back (CodeRabbit on #238). Whether
    the lock went or not, it steps down."""
    from notesmcp.core.errors import AdapterError
    from notesmcp.storage.postgres.driver import _SERVER_LOCK, PostgresDatabase

    dsn = await fresh_postgres_dsn(postgres_container)
    old = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    await old.open()
    real_unlock = old._unlock

    async def lost_answer(conn: Any, key: int) -> None:
        await real_unlock(conn, key)
        if key == _SERVER_LOCK:
            raise AdapterError(backend="postgres", message="connection lost")

    monkeypatch.setattr(old, "_unlock", lost_answer)
    new = PostgresDatabase(dsn, handoff_wait_s=_WAIT_S)
    try:
        await old.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        await asyncio.wait_for(new.open(), _WAIT_S)
        await _wait_until(lambda: not old.is_writable())
        assert not old.claim_background_work()
        with pytest.raises(DatabaseBusyError, match="handing over"):
            await _write(old, "still mine?")
        await _write(new, "new")
    finally:
        await new.close()
        await old.close()
