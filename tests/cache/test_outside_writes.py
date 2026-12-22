"""Every write goes through ``transaction()``, never the shared read connection.

A write on the shared connection while another task holds the write lock sat in SQLite's busy wait
on that connection, and every read in the app queued behind it, up to ``busy_timeout`` (CACHE-019).
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import re
import textwrap
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from notesmcp.agents.messaging import register
from notesmcp.cache._host import RUNS_IN_TRANSACTION
from notesmcp.cache.agents import AgentStore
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


def _writing_methods(cls: type) -> dict[str, bool]:
    """Every method of ``cls`` that writes: opens a block, runs a write statement, or calls one."""
    sources: dict[str, ast.AST] = {}
    writes: dict[str, bool] = {}
    for name in dir(cls):
        method = inspect.getattr_static(cls, name)
        if not inspect.iscoroutinefunction(method):
            continue
        writes[name] = bool(getattr(method, RUNS_IN_TRANSACTION, False))
        sources[name] = ast.parse(textwrap.dedent(inspect.getsource(inspect.unwrap(method))))
    changed = True
    while changed:  # a method that calls a writing method writes too
        changed = False
        for name, tree in sources.items():
            if writes[name]:
                continue
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                    continue
                called = node.func.attr
                on_self = isinstance(node.func.value, ast.Name) and node.func.value.id == "self"
                if called in ("execute", "executemany", "run_script") or (
                    on_self and (called == "transaction" or writes.get(called, False))
                ):
                    writes[name] = changed = True
                    break
    return writes


# Runs once at startup, before any read is served, and opens its own blocks per migration.
_RUNS_BEFORE_SERVING = {"migrate"}


@pytest.mark.parametrize("store", [UnifiedCache, AgentStore])
def test_every_public_cache_method_that_writes_runs_on_the_writer(store: type) -> None:
    # Without @writes a public method borrows a reader for the whole call, then waits for the
    # write lock: four of them during a sync took every reader and froze all reads (PERF-001).
    writing = _writing_methods(store)
    borrowing = [
        name
        for name, writes in writing.items()
        if writes
        and not name.startswith("_")
        and name not in _RUNS_BEFORE_SERVING
        and not getattr(inspect.getattr_static(store, name), RUNS_IN_TRANSACTION, False)
    ]
    assert borrowing == [], f"mark these @writes: {borrowing}"


async def test_reads_go_on_while_tag_writes_wait_for_the_write_lock(cache: UnifiedCache) -> None:
    for n in range(4):
        await cache.upsert_tag(id=f"t{n}", name=f"tag-{n}")
    held = asyncio.Event()
    release = asyncio.Event()

    async def hold() -> None:
        async with cache.transaction():
            held.set()
            await release.wait()

    holder = asyncio.create_task(hold())
    await held.wait()
    # One more than the readers: each would hold a reader while it queues for the write lock.
    renames = [asyncio.create_task(cache.rename_tag(f"t{n}", f"renamed-{n}")) for n in range(4)]
    await asyncio.sleep(0.2)
    try:
        await asyncio.wait_for(cache.list_tag_rows(), timeout=2)
    finally:
        release.set()
        await asyncio.gather(holder, *renames)
