"""A transaction() block must not swallow, or be broken by, writes from other tasks."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.credentials.store import CredentialStore


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = UnifiedCache(path=str(tmp_path / "tx.db"))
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
