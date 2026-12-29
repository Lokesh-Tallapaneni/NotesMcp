"""Benchmark guard at 10,000 items per source (audit P2-13).

A fake provider syncs 10,000 tasks through the real sync path, beside 10,000 local tasks (half
with due dates), on a SQLite file. Then the read models the pages use are timed: the item page,
Today and the first Tasks page. Budgets are generous, as in the load smoke test: they catch a
return to per-row or scan-everything work, not small slowdowns. ``NOTESMCP_BENCH_OUT=<file>``
writes the measured seconds as JSON, so a change such as a new index can be compared by numbers.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import respx

from notesmcp.aggregator import AggregatorService, build_sources
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import lookup
from notesmcp.services.items import item_view
from notesmcp.services.tasks import tasks_view
from notesmcp.services.today import today_view
from tests.databases import ON_POSTGRES, make_cache
from tests.providers._context import source_context
from tests.registry.fake_provider.client import BASE_URL
from tests.registry.fake_provider.source import AcmeSource
from tests.registry.fake_provider.spec import ACME_SPEC, NAME

ITEMS = 10_000
# Every write to Postgres is a round trip; a shared CI machine took 64 s there.
SYNC_BUDGET_SECS = 180.0 if ON_POSTGRES else 60.0
READ_BUDGET_SECS = 3.0
_USER = "me@example.com"
_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _acme_registered() -> Iterator[None]:
    with lookup.extended(ACME_SPEC):
        yield


async def _seed_local_tasks(cache: UnifiedCache) -> None:
    conn = cache._require_conn()
    stamp = _NOW.isoformat()
    rows = [
        (
            f"B{i:06d}",
            f"local task {i}",
            (_NOW + timedelta(days=i % 30 - 10)).isoformat() if i % 2 == 0 else None,
            stamp,
            stamp,
        )
        for i in range(ITEMS)
    ]
    await conn.execute("BEGIN")
    await conn.executemany(
        "INSERT INTO items (id, source, external_id, title, is_task, due_at, created_at, "
        "updated_at) VALUES (?, 'local', ?, ?, 1, ?, ?, ?)",
        [(r[0], r[0], r[1], r[2], r[3], r[4]) for r in rows],
    )
    await conn.execute("COMMIT")


@pytest.fixture
async def bench(tmp_path: Path) -> AsyncIterator[tuple[AggregatorService, dict[str, float]]]:
    cache = make_cache(str(tmp_path / "bench.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    sources[NAME] = AcmeSource(
        source_context(cache, NAME, settings, creds={"token": "t", "user": _USER})
    )
    svc = AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store, clock=lambda: _NOW
    )
    timings: dict[str, float] = {}
    tasks = [
        {"id": f"a-{i}", "title": f"acme task {i}", "assignee": _USER if i % 4 == 0 else None}
        for i in range(ITEMS)
    ]
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as api:
        api.get("/v1/me").respond(200, json={"user": _USER})
        api.get("/v1/tasks").respond(200, json={"tasks": tasks})
        started = time.perf_counter()
        result = await svc.sync_source(NAME)
        timings["sync_10k"] = time.perf_counter() - started
    assert result.outcome == "ok" and result.items_upserted == ITEMS
    await _seed_local_tasks(cache)
    yield svc, timings
    out = os.environ.get("NOTESMCP_BENCH_OUT")
    if out:
        Path(out).write_text(json.dumps(timings, indent=2, sort_keys=True), encoding="utf-8")
    await svc.close()
    await cache.close()


async def _best_of_three(read: Callable[[], Awaitable[Any]]) -> float:
    best = float("inf")
    for _ in range(3):
        started = time.perf_counter()
        await read()
        best = min(best, time.perf_counter() - started)
    return best


async def test_sync_and_page_reads_stay_within_budget(
    bench: tuple[AggregatorService, dict[str, float]],
) -> None:
    svc, timings = bench
    assert timings["sync_10k"] < SYNC_BUDGET_SECS, timings
    row = await svc.cache.get_item_by_external(source=NAME, external_id="a-5000")
    assert row is not None
    item_id = str(row["id"])
    reads: dict[str, Callable[[], Awaitable[Any]]] = {
        "item_view": lambda: item_view(svc, item_id),
        "today_view": lambda: today_view(svc),
        "tasks_view": lambda: tasks_view(svc),
    }
    for name, read in reads.items():
        timings[name] = await _best_of_three(read)
    await svc.add_item(title="one more", is_task=True)
    started = time.perf_counter()
    await today_view(svc)  # the first read after a write rebuilds the relationship snapshot
    timings["today_view_after_write"] = time.perf_counter() - started
    slow = {k: round(v, 3) for k, v in timings.items() if k != "sync_10k" and v > READ_BUDGET_SECS}
    assert slow == {}, timings
