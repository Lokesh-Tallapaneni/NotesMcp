"""What every ``Database`` driver promises the cache (WP9, US-2)."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.storage.contract import Backend, Database


async def _ids(db: Database) -> list[str]:
    return [str(r["id"]) for r in await db.fetch_all("SELECT id FROM t ORDER BY id")]


async def test_execute_returns_the_rowcount(database: Database) -> None:
    assert await database.execute("INSERT INTO t (id, n) VALUES (?, ?)", ("a", 1)) == 1
    assert (
        await database.executemany("INSERT INTO t (id, n) VALUES (?, ?)", [("b", 2), ("c", 3)]) == 2
    )
    assert await database.execute("UPDATE t SET n = n + 1 WHERE n > :floor", {"floor": 1}) == 2


async def test_rows_read_by_position_name_and_as_a_dict(database: Database) -> None:
    await database.execute("INSERT INTO t (id, n) VALUES ('a', 1)")
    row = await database.fetch_one("SELECT id AS c, n FROM t")
    assert row is not None
    assert (row[0], row["c"], dict(row)) == ("a", "a", {"c": "a", "n": 1})
    assert await database.fetch_one("SELECT id FROM t WHERE id = 'zz'") is None
    assert [r["c"] async for r in database.stream("SELECT id AS c FROM t")] == ["a"]


async def test_a_block_commits_all_its_writes(database: Database) -> None:
    async with database.transaction() as db:
        await db.execute("INSERT INTO t (id) VALUES ('a')")
        await db.execute("INSERT INTO t (id) VALUES ('b')")
        assert database.in_transaction()
    assert not database.in_transaction()
    assert await _ids(database) == ["a", "b"]


async def test_an_exception_rolls_the_block_back(database: Database) -> None:
    with pytest.raises(RuntimeError):
        async with database.transaction() as db:
            await db.execute("INSERT INTO t (id) VALUES ('a')")
            raise RuntimeError("stop")
    assert await _ids(database) == []


async def test_commit_false_keeps_nothing(database: Database) -> None:
    async with database.transaction(commit=False) as db:
        await db.execute("INSERT INTO t (id) VALUES ('a')")
        assert await _ids(db) == ["a"]
    assert await _ids(database) == []


async def test_a_nested_block_rolls_back_only_its_own_rows(database: Database) -> None:
    async with database.transaction() as db:
        await db.execute("INSERT INTO t (id) VALUES ('outer')")
        with pytest.raises(RuntimeError):
            async with db.transaction():
                await db.execute("INSERT INTO t (id) VALUES ('inner')")
                raise RuntimeError("inner fails")
    assert await _ids(database) == ["outer"]


async def test_deferred_callbacks_run_after_commit_and_never_after_rollback(
    database: Database,
) -> None:
    seen: list[str] = []

    async def committed_rows() -> None:
        seen.append(",".join(await _ids(database)))

    async with database.transaction() as db:
        await db.execute("INSERT INTO t (id) VALUES ('a')")
        await db.defer_until_commit(committed_rows)
        assert seen == []
    assert seen == ["a"]
    with pytest.raises(RuntimeError):
        async with database.transaction() as db:
            await db.defer_until_commit(lambda: seen.append("rolled back"))
            raise RuntimeError("stop")
    await database.defer_until_commit(lambda: seen.append("now"))
    assert seen == ["a", "now"]


async def test_a_write_from_another_task_never_joins_the_open_block(database: Database) -> None:
    inside = asyncio.Event()

    async def other() -> None:
        await inside.wait()
        async with database.transaction() as db:
            await db.execute("INSERT INTO t (id) VALUES ('other')")

    task = asyncio.create_task(other())
    with pytest.raises(RuntimeError):
        async with database.transaction() as db:
            await db.execute("INSERT INTO t (id) VALUES ('mine')")
            inside.set()
            await asyncio.sleep(0.05)
            raise RuntimeError("undo mine")
    await task
    assert await _ids(database) == ["other"]


async def test_cancelling_a_block_leaves_no_transaction_open(database: Database) -> None:
    inside = asyncio.Event()

    async def stuck() -> None:
        async with database.transaction() as db:
            await db.execute("INSERT INTO t (id) VALUES ('cancelled')")
            inside.set()
            await asyncio.sleep(10)

    task = asyncio.create_task(stuck())
    await inside.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not database.in_transaction()
    async with asyncio.timeout(2), database.transaction() as db:
        await db.execute("INSERT INTO t (id) VALUES ('next')")
    assert await _ids(database) == ["next"]


async def test_a_block_cancelled_twice_while_it_begins_leaves_no_transaction_open(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At shutdown every task is cancelled while its parent (gather, wait_for) cancels it again.
    The driver's statement keeps running once handed over (aiosqlite's thread), so a second cancel
    must not let the block give up before its BEGIN lands: it then saw no transaction to roll
    back, left one open on the writer, and the next block failed to begin (test_bind_failure's
    rare hang)."""
    real = database._run  # type: ignore[attr-defined]
    handed_over, go = asyncio.Event(), asyncio.Event()

    async def gated(conn: object, sql: str, params: object) -> object:
        async def statement() -> object:
            await go.wait()
            return await real(conn, sql, params)

        if sql.lstrip().upper().startswith("BEGIN") and not go.is_set():
            running = asyncio.ensure_future(statement())  # runs to the end, as a thread would
            handed_over.set()
            return await asyncio.shield(running)
        return await real(conn, sql, params)

    monkeypatch.setattr(database, "_run", gated)

    async def block() -> None:
        async with database.transaction() as db:
            await db.execute("INSERT INTO t (id) VALUES ('cancelled')")

    task = asyncio.create_task(block())
    await handed_over.wait()
    task.cancel()
    for _ in range(3):
        await asyncio.sleep(0)
    task.cancel()
    for _ in range(3):
        await asyncio.sleep(0)
    go.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with asyncio.timeout(2), database.transaction() as db:
        await db.execute("INSERT INTO t (id) VALUES ('next')")
    assert await _ids(database) == ["next"]


async def test_a_read_outside_a_block_sees_a_row_committed_a_moment_before(
    database: Database,
) -> None:
    await database.execute("INSERT INTO t (id) VALUES ('a')")
    # Another request's read is still fetching: it must not pin the snapshot this one reads.
    async with database.reading():
        rows = database.stream("SELECT id FROM t")
        first = await anext(aiter(rows))
        async with database.transaction() as db:
            await db.execute("INSERT INTO t (id) VALUES ('b')")
        async with database.reading():
            assert await _ids(database) == ["a", "b"]
        assert first["id"] == "a"
        await rows.aclose()  # type: ignore[attr-defined]


async def test_a_backup_copies_a_sqlite_file_and_a_postgres_database_points_at_its_host(
    database: Database, tmp_path: Path
) -> None:
    await database.execute("INSERT INTO t (id) VALUES ('kept')")
    target = tmp_path / "backup.db"
    if database.backend is Backend.POSTGRES:
        with pytest.raises(ValidationError, match="pg_dump"):
            await database.backup_to(target)
        assert not target.exists()
    else:
        await database.backup_to(target)
        with sqlite3.connect(target) as copy:
            assert copy.execute("SELECT id FROM t").fetchall() == [("kept",)]
