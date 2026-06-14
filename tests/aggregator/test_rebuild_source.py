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
    src = await LocalSource.from_credentials(cache=cache, creds={})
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
