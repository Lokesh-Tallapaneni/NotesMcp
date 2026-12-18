"""A sync run never makes a person's write wait, and never undoes a write that lands during it."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from notesmcp.aggregator import sync as sync_module
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache._provider_store import SourceStore
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.ids import ItemId
from notesmcp.providers.contract import SyncResult
from tests.aggregator.test_remote_writes_extended import _make_svc, _seed_remote, _Source
from tests.databases import make_cache

Page = Callable[[SourceStore], Awaitable[object]]


class _PausedSync(_Source):
    """A source whose sync reads upstream, waits for ``release``, then applies what it read."""

    def __init__(self, cache: UnifiedCache, page: Page) -> None:
        super().__init__("github")
        self._store = cache.get_source_store("github")
        self._page = page
        self.read = asyncio.Event()
        self.release = asyncio.Event()

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        self.calls.append(("mark_done", {"external_id": external_id}))

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        self.read.set()
        await self.release.wait()
        await self._page(self._store)
        return SyncResult(items_upserted=1, items_deleted=0, duration_ms=0, outcome="ok")


async def _upstream_copy(store: SourceStore) -> None:
    """The item as the run read it, before the person's write: still open."""
    item_id = await store.upsert_item(
        id="R1", external_id="42", title="remote item", body="", is_task=True, done=False
    )
    await store.reconcile_tags(item_id, set())


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    await _seed_remote(c)
    yield c
    await c.close()


def _service(cache: UnifiedCache, page: Page) -> tuple[AggregatorService, _PausedSync]:
    source = _PausedSync(cache, page)
    return _make_svc(cache, {"local": _Source("local", is_remote=False), "github": source}), source


async def _while_a_sync_waits(
    svc: AggregatorService, source: _PausedSync, write: Callable[[], Awaitable[object]]
) -> SyncResult:
    running = asyncio.create_task(svc.sync_source("github"))
    await source.read.wait()
    try:
        await asyncio.wait_for(write(), timeout=2)
    finally:
        source.release.set()
    return await running


async def test_a_write_does_not_wait_for_a_running_sync(cache: UnifiedCache) -> None:
    svc, source = _service(cache, _upstream_copy)
    result = await _while_a_sync_waits(svc, source, lambda: svc.mark_done(ItemId("R1")))
    assert result.outcome == "ok"
    assert source.calls == [("mark_done", {"external_id": "42"})]


async def test_a_page_read_before_a_write_does_not_undo_it(cache: UnifiedCache) -> None:
    svc, source = _service(cache, _upstream_copy)
    await _while_a_sync_waits(svc, source, lambda: svc.mark_done(ItemId("R1")))
    row = await cache.get_item_row("R1")
    assert row is not None and bool(row["done"])


async def test_the_next_run_brings_in_the_source_copy_again(cache: UnifiedCache) -> None:
    svc, source = _service(cache, _upstream_copy)
    await _while_a_sync_waits(svc, source, lambda: svc.mark_done(ItemId("R1")))
    source.read.clear()
    await svc.sync_source("github")  # release stays set: this run reads after the write
    row = await cache.get_item_row("R1")
    assert row is not None and not bool(row["done"])


SWEEPS: dict[str, Page] = {
    "missing upstream": lambda store: store.remove_missing_upstream([]),
    "reported deleted": lambda store: store.remove_by_external_id(["42"]),
}


@pytest.mark.parametrize("sweep", SWEEPS)
async def test_a_sweep_listed_before_a_write_keeps_the_item(
    cache: UnifiedCache, sweep: str
) -> None:
    svc, source = _service(cache, SWEEPS[sweep])
    await _while_a_sync_waits(svc, source, lambda: svc.mark_done(ItemId("R1")))
    assert await cache.get_item_row("R1") is not None


async def test_two_runs_of_one_source_never_overlap(cache: UnifiedCache) -> None:
    running = 0
    most = 0

    async def page(store: SourceStore) -> None:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.05)
        running -= 1

    svc, source = _service(cache, page)
    source.release.set()
    await asyncio.gather(svc.sync_source("github"), svc.sync_source("github"))
    assert most == 1


async def test_a_run_past_the_limit_fails_and_says_so(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sync_module, "SYNC_RUN_LIMIT_S", 0.1)
    svc, source = _service(cache, _upstream_copy)
    noted: list[str] = []
    monkeypatch.setattr(source, "note_sync_failure", noted.append)
    result = await asyncio.wait_for(svc.sync_source("github"), timeout=5)
    assert result.outcome == "failed"
    assert noted == ["The sync did not finish within 0.1 seconds."]
    await asyncio.wait_for(svc.mark_done(ItemId("R1")), timeout=2)
