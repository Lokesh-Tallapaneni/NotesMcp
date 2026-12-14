"""Every write goes through ``transaction()``, never the shared read connection.

A write on the shared connection while another task holds the write lock sat in SQLite's busy wait
on that connection, and every read in the app queued behind it, up to ``busy_timeout`` (CACHE-019).
"""

from __future__ import annotations

import ast
import asyncio
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from notesmcp.agents.messaging import register
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp"
_OWNERS = [
    "agents/messaging.py",
    "credentials/store.py",
    "security/api_keys.py",
    "security/settings_store.py",
]
_WRITE = re.compile(r"\b(INSERT|UPDATE|DELETE FROM|REPLACE INTO)\b")


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _agent_write(cache: UnifiedCache) -> None:
    await register(cache, prefix="nmcp_a", display_name="A")


async def _cache_write(cache: UnifiedCache) -> None:
    await cache.pin_item("x")


@pytest.mark.parametrize("write_one", [_agent_write, _cache_write])
async def test_a_write_during_a_transaction_does_not_stall_reads(
    cache: UnifiedCache, write_one: Callable[[UnifiedCache], Awaitable[None]]
) -> None:
    held = asyncio.Event()

    async def hold() -> None:
        async with cache.transaction() as conn:
            await conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES ('probe', '1', 't')"
            )
            held.set()
            await asyncio.sleep(1.0)

    async def write() -> None:
        await held.wait()
        await write_one(cache)

    async def read() -> float:
        await held.wait()
        await asyncio.sleep(0.2)
        start = time.monotonic()
        async with cache.connect() as conn, conn.execute("SELECT COUNT(*) FROM items") as cur:
            await cur.fetchone()
        return time.monotonic() - start

    _, _, waited = await asyncio.gather(hold(), write(), read())
    assert waited < 0.4, f"a read waited {waited:.2f}s behind a blocked write"


@pytest.mark.parametrize("module", _OWNERS)
def test_no_write_runs_inside_a_connect_block(module: str) -> None:
    block = ""
    for line in (SRC / module).read_text(encoding="utf-8").splitlines():
        if "connect()" in line or "transaction(" in line:
            block = line
        elif _WRITE.search(line) and not line.lstrip().startswith("#"):
            assert "connect()" not in block, f"{module}: {line.strip()}"


# Run by migrate() inside the migration's own transaction, before any other writer exists.
_MIGRATION_STEPS = {"_align_legacy_unified_columns", "_index_cached_mentions"}


def test_every_cache_method_that_writes_outside_a_block_is_marked_writes() -> None:
    bare = []
    for path in sorted((SRC / "cache").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for fn in ast.walk(ast.parse(text)):
            if not isinstance(fn, ast.AsyncFunctionDef) or fn.name in _MIGRATION_STEPS:
                continue
            body = ast.get_source_segment(text, fn) or ""
            marked = any(isinstance(d, ast.Name) and d.id == "writes" for d in fn.decorator_list)
            writes_bare = "_require_conn()" in body and "transaction(" not in body
            if _WRITE.search(body) and writes_bare and not marked:
                bare.append(f"{path.name}:{fn.name}")
    assert not bare, bare


async def test_a_marked_write_joins_and_rolls_back_with_its_callers_block(
    cache: UnifiedCache,
) -> None:
    await cache.pin_item("a")
    async with cache.transaction():
        await cache.pin_item("b")
    with pytest.raises(RuntimeError):
        async with cache.transaction():
            await cache.pin_item("c")
            raise RuntimeError
    assert sorted(await cache.list_pinned_ids()) == ["a", "b"]
