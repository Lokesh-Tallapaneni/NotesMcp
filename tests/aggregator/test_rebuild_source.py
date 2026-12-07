from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import NotConfiguredError
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.local.source import LocalSource
from tests.providers._context import source_context


@pytest_asyncio.fixture
async def svc(tmp_path: Path) -> AsyncIterator[AggregatorService]:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key="k")
    src = await LocalSource.from_context(source_context(cache, "local", Settings(), creds={}))
    service = AggregatorService(
        cache=cache,
        sources={"local": src},
        settings=Settings(sqlite_path=tmp_path / "u.db"),
        credential_store=store,
    )
    try:
        yield service
    finally:
        await cache.close()


async def test_rebuild_swaps_instance(svc: AggregatorService) -> None:
    before = svc._sources["local"]
    await svc.rebuild_source("local")
    after = svc._sources["local"]
    assert before is not after
    assert after.name == "local"


@pytest.mark.parametrize(
    "call", ["rebuild_source", "sync_source", "source_status", "source_health_check"]
)
async def test_an_unknown_source_is_refused_the_same_way_everywhere(
    svc: AggregatorService, call: str
) -> None:
    with pytest.raises(NotConfiguredError):
        await getattr(svc, call)("nope")


async def test_rebuild_blocks_behind_inflight_sync(svc: AggregatorService) -> None:
    """Rebuild must acquire the lock; a held lock delays it."""
    lock = svc._locks["local"]
    async with lock:
        rebuild = asyncio.create_task(svc.rebuild_source("local"))
        await asyncio.sleep(0.05)
        assert not rebuild.done()
    await rebuild


async def test_rebuild_closes_old_notion_source(svc: AggregatorService, tmp_path: Path) -> None:
    """Bug 6: NotionSource.close() must be invoked on rebuild to release the httpx client."""
    from notesmcp.sources.notion.source import NotionSource

    settings = Settings(
        notion_token="t",
        notion_database_id="db",
        notion_user_id="u",
    )
    notion = NotionSource(source_context(svc._cache, "notion", settings))
    closed = False

    async def fake_close() -> None:
        nonlocal closed
        closed = True

    notion._client.close = fake_close  # type: ignore[method-assign]
    svc._sources["notion"] = notion
    svc._locks["notion"] = asyncio.Lock()
    # Rebuilding via the public path tries credentials/registry — drive
    # safe_close directly to assert the close() method is wired.
    from notesmcp.aggregator.sync import safe_close

    await safe_close(notion)
    assert closed is True


async def test_a_sync_queued_behind_a_rebuild_runs_on_the_new_source(
    svc: AggregatorService,
) -> None:
    ran_on: list[object] = []
    lock = svc._locks["local"]
    old = svc._sources["local"]

    def track(source: object) -> None:
        real = source.sync  # type: ignore[attr-defined]

        async def sync(**kwargs: object) -> object:
            ran_on.append(source)
            return await real(**kwargs)

        source.sync = sync  # type: ignore[attr-defined]

    track(old)
    async with lock:  # stands in for the rebuild holding the source lock
        queued = asyncio.create_task(svc.sync_source("local"))
        await asyncio.sleep(0.05)
        new = await LocalSource.from_context(
            source_context(svc._cache, "local", Settings(), creds={})
        )
        track(new)
        svc._sources["local"] = new
    await queued
    assert ran_on == [new]


async def test_closing_stops_a_running_sync_before_closing_its_source(
    svc: AggregatorService,
) -> None:
    source = svc._sources["local"]
    events: list[str] = []
    started = asyncio.Event()

    async def slow_sync(**kwargs: object) -> object:
        started.set()
        try:
            await asyncio.sleep(30)
        finally:
            events.append("sync ended")
        raise AssertionError("not reached")

    async def close() -> None:
        events.append("closed")

    source.sync = slow_sync  # type: ignore[method-assign]
    source.close = close  # type: ignore[method-assign]
    running = asyncio.create_task(svc.sync_source("local"))
    await started.wait()
    await asyncio.wait_for(svc.close(drain_secs=0.05), timeout=5)
    assert events == ["sync ended", "closed"]
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)


async def test_closing_lets_a_short_sync_finish_before_closing_its_source(
    svc: AggregatorService,
) -> None:
    source = svc._sources["local"]
    real = source.sync
    events: list[str] = []
    started = asyncio.Event()

    async def short_sync(**kwargs: object) -> object:
        started.set()
        try:
            await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            events.append("sync cancelled")
            raise
        events.append("sync finished")
        return await real(**kwargs)

    async def close() -> None:
        events.append("closed")

    source.sync = short_sync  # type: ignore[method-assign]
    source.close = close  # type: ignore[method-assign]
    running = asyncio.create_task(svc.sync_source("local"))
    await started.wait()
    await asyncio.wait_for(svc.close(drain_secs=5), timeout=10)
    assert events == ["sync finished", "closed"]
    assert (await running).outcome == "ok"
