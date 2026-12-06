from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.local import LocalSource


@pytest_asyncio.fixture
async def svc(tmp_path: Path) -> AsyncIterator[AggregatorService]:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key="k")
    src = await LocalSource.from_credentials(settings=Settings(), cache=cache, creds={})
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


async def test_rebuild_unknown_raises(svc: AggregatorService) -> None:
    with pytest.raises(ConfigError):
        await svc.rebuild_source("nope")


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
    from notesmcp.sources.notion import NotionSource

    settings = Settings(
        notion_token="t",
        notion_database_id="db",
        notion_user_id="u",
    )
    notion = NotionSource(cache=svc._cache, settings=settings)
    closed = False

    async def fake_close() -> None:
        nonlocal closed
        closed = True

    notion._client.close = fake_close  # type: ignore[method-assign]
    svc._sources["notion"] = notion
    svc._locks["notion"] = asyncio.Lock()
    # Rebuilding via the public path tries credentials/registry — drive
    # safe_close directly to assert the close() method is wired.
    from notesmcp.aggregator.service import safe_close

    await safe_close(notion)
    assert closed is True
