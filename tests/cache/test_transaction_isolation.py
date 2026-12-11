"""A transaction() block must not swallow, or be broken by, writes from other tasks."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import aiosqlite
import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.credentials.store import CredentialStore
from tests.databases import SQLITE_FILE_LOCK, SQLITE_FILE_READ, make_cache


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = make_cache(str(tmp_path / "tx.db"))
    await cache.open()
    await cache.migrate()
    return cache


async def _item_ids(cache: UnifiedCache) -> set[str]:
    async with cache.connect() as conn, conn.execute("SELECT id FROM items") as cur:
        return {row[0] async for row in cur}


async def test_another_tasks_write_survives_a_rolled_back_transaction(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    inside = asyncio.Event()

    async def failing_transaction() -> None:
        async with cache.transaction():
            await cache.upsert_item(id="in-tx", source="local", external_id=None, title="a")
            inside.set()
            await asyncio.sleep(0.2)
            raise RuntimeError("validation failed")

    async def unrelated_writer() -> None:
        await inside.wait()
        await cache.upsert_item(id="other", source="local", external_id=None, title="b")

    try:
        results = await asyncio.gather(
            failing_transaction(), unrelated_writer(), return_exceptions=True
        )
        assert isinstance(results[0], RuntimeError)
        assert await _item_ids(cache) == {"other"}
    finally:
        await cache.close()


async def test_a_transaction_commits_everything_written_inside_it(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        async with cache.transaction():
            await cache.upsert_item(id="one", source="local", external_id=None, title="a")
            await cache.upsert_item(id="two", source="local", external_id=None, title="b")
        assert await _item_ids(cache) == {"one", "two"}
    finally:
        await cache.close()


async def test_key_rotation_waits_for_an_open_transaction_instead_of_failing(
    tmp_path: Path,
) -> None:
    cache = await _open(tmp_path)
    store = CredentialStore(cache=cache, master_key="old-key")
    await store.set("github", "token", "secret")
    inside = asyncio.Event()

    async def open_transaction() -> None:
        async with cache.transaction():
            await cache.upsert_item(id="in-tx", source="local", external_id=None, title="a")
            inside.set()
            await asyncio.sleep(0.2)

    async def rotate() -> None:
        await inside.wait()
        await store.rotate_master_key(new_key="new-key")

    try:
        results = await asyncio.gather(open_transaction(), rotate(), return_exceptions=True)
        errors = [r for r in results if isinstance(r, BaseException)]
        assert errors == []
        assert await store.get("github", "token") == "secret"
        assert await _item_ids(cache) == {"in-tx"}
    finally:
        await cache.close()


async def test_verify_write_path_keeps_a_concurrent_writers_row(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        results = await asyncio.gather(
            cache.verify_write_path(),
            cache.upsert_item(id="real", source="local", external_id=None, title="kept"),
        )
        assert results[0] is None
        assert await _item_ids(cache) == {"real"}
    finally:
        await cache.close()


@pytest.mark.parametrize("repeat", range(3))
async def test_overlapping_transactions_do_not_interleave(tmp_path: Path, repeat: int) -> None:
    cache = await _open(tmp_path)
    order: list[str] = []

    async def run(name: str) -> None:
        async with cache.transaction():
            order.append(f"{name}:start")
            await cache.upsert_item(id=name, source="local", external_id=None, title=name)
            await asyncio.sleep(0)
            order.append(f"{name}:end")

    try:
        await asyncio.gather(run("a"), run("b"))
        assert order in (
            ["a:start", "a:end", "b:start", "b:end"],
            ["b:start", "b:end", "a:start", "a:end"],
        )
        assert await _item_ids(cache) == {"a", "b"}
    finally:
        await cache.close()


async def _record_change(cache: UnifiedCache, item_id: str) -> None:
    await cache.record_item_change(
        item_id=item_id,
        op="update",
        actor_prefix="k",
        actor_label="key",
        request_id=None,
        by_agent=False,
    )


@SQLITE_FILE_READ
async def test_an_event_inside_a_transaction_is_delivered_after_the_rows_are_visible(
    tmp_path: Path,
) -> None:
    cache = await _open(tmp_path)
    visible_when_announced: list[bool] = []

    def listener(event: dict[str, Any]) -> None:
        with closing(sqlite3.connect(tmp_path / "tx.db")) as reader:
            row = reader.execute("SELECT 1 FROM items WHERE id = ?", (event["item_id"],))
            visible_when_announced.append(row.fetchone() is not None)

    cache.set_change_listener(listener)
    try:
        async with cache.transaction():
            await cache.upsert_item(id="one", source="local", external_id=None, title="a")
            await _record_change(cache, "one")
            assert visible_when_announced == []
        assert visible_when_announced == [True]
    finally:
        await cache.close()


async def test_a_rolled_back_transaction_announces_nothing(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    events: list[dict[str, Any]] = []
    cache.set_change_listener(events.append)
    try:
        with pytest.raises(RuntimeError):
            async with cache.transaction():
                await cache.upsert_item(id="one", source="local", external_id=None, title="a")
                await _record_change(cache, "one")
                raise RuntimeError("validation failed")
        async with cache.transaction(commit=False):
            await _record_change(cache, "one")
        assert events == []
    finally:
        await cache.close()


async def test_a_change_outside_a_transaction_is_announced_at_once(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    events: list[dict[str, Any]] = []
    cache.set_change_listener(events.append)
    try:
        await _record_change(cache, "one")
        assert [e["item_id"] for e in events] == ["one"]
    finally:
        await cache.close()


async def test_cancelling_a_task_inside_a_block_rolls_back_and_frees_the_writer(
    tmp_path: Path,
) -> None:
    cache = await _open(tmp_path)
    inside = asyncio.Event()

    async def stuck() -> None:
        async with cache.transaction():
            await cache.upsert_item(id="cancelled", source="local", external_id=None, title="a")
            inside.set()
            await asyncio.sleep(10)

    try:
        task = asyncio.create_task(stuck())
        await inside.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        async with asyncio.timeout(2), cache.transaction():
            await cache.upsert_item(id="next", source="local", external_id=None, title="b")
        assert await _item_ids(cache) == {"next"}
    finally:
        await cache.close()


@SQLITE_FILE_LOCK
async def test_cancelling_a_task_waiting_to_begin_leaves_the_writer_usable(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    other = sqlite3.connect(tmp_path / "tx.db", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")

    async def waiting() -> None:
        async with cache.transaction():
            await cache.upsert_item(id="never", source="local", external_id=None, title="a")

    try:
        task = asyncio.create_task(waiting())
        await asyncio.sleep(0.2)
        task.cancel()
        other.execute("ROLLBACK")
        with pytest.raises(asyncio.CancelledError):
            await task
        async with asyncio.timeout(2), cache.transaction():
            await cache.upsert_item(id="next", source="local", external_id=None, title="b")
        assert await _item_ids(cache) == {"next"}
    finally:
        other.close()
        await cache.close()


async def test_a_task_that_outlives_its_block_falls_back_to_the_shared_connection(
    tmp_path: Path,
) -> None:
    cache = await _open(tmp_path)
    block_done = asyncio.Event()

    async def late_reader() -> str | None:
        await block_done.wait()
        row = await cache.get_item_row("one")
        return None if row is None else str(row["title"])

    try:
        async with cache.transaction():
            await cache.upsert_item(id="one", source="local", external_id=None, title="a")
            late = asyncio.create_task(late_reader())
        block_done.set()
        assert await late == "a"
    finally:
        await cache.close()


async def test_sequential_transactions_reuse_one_writer_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = await _open(tmp_path)
    connects = 0
    real_connect = aiosqlite.connect

    def counting_connect(*args: Any, **kwargs: Any) -> aiosqlite.Connection:
        nonlocal connects
        connects += 1
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(aiosqlite, "connect", counting_connect)
    try:
        async with cache.transaction() as first:
            await cache.upsert_item(id="one", source="local", external_id=None, title="a")
        async with cache.transaction() as second:
            await cache.upsert_item(id="two", source="local", external_id=None, title="b")
        assert first is second
        assert connects == 0
    finally:
        await cache.close()


async def test_a_nested_block_joins_the_outer_one_and_rolls_back_alone(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    committed: list[str] = []
    try:
        async with asyncio.timeout(5), cache.transaction() as conn:
            await cache.upsert_item(id="outer", source="local", external_id=None, title="a")
            with pytest.raises(RuntimeError):
                async with cache.transaction():
                    await cache.upsert_item(id="inner", source="local", external_id=None, title="b")
                    cache._db.current_block().on_commit(lambda: committed.append("inner"))  # type: ignore[union-attr]
                    raise RuntimeError("one row failed")
            async with cache.transaction():
                await cache.upsert_item(id="kept", source="local", external_id=None, title="c")
                cache._db.current_block().on_commit(lambda: committed.append("kept"))  # type: ignore[union-attr]
            assert conn.in_transaction
            assert committed == [], "nothing runs before the outer COMMIT"
        assert await _item_ids(cache) == {"outer", "kept"}
        assert committed == ["kept"]
    finally:
        await cache.close()


async def test_an_outer_rollback_undoes_a_released_nested_block(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        with pytest.raises(RuntimeError):
            async with asyncio.timeout(5), cache.transaction():
                async with cache.transaction():
                    await cache.upsert_item(id="inner", source="local", external_id=None, title="b")
                raise RuntimeError("the page failed later")
        assert await _item_ids(cache) == set()
    finally:
        await cache.close()
