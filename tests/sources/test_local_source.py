from __future__ import annotations

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.providers.contract import SyncResult
from notesmcp.sources.local.source import LocalSource
from tests.databases import make_cache
from tests.providers._context import source_context


@pytest.fixture
async def cache(tmp_path) -> UnifiedCache:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_local_source_is_not_remote(cache) -> None:
    src = LocalSource(source_context(cache, "local"))
    assert src.name == "local"
    assert src.is_remote is False


@pytest.mark.asyncio
async def test_local_sync_is_noop(cache) -> None:
    src = LocalSource(source_context(cache, "local"))
    result = await src.sync(since=None, identity=None)
    assert isinstance(result, SyncResult)
    assert result.items_upserted == 0
    assert result.outcome == "ok"


@pytest.mark.asyncio
async def test_local_health_check_always_green(cache) -> None:
    src = LocalSource(source_context(cache, "local"))
    hc = await src.health_check()
    assert hc.healthy is True


@pytest.mark.asyncio
async def test_local_backend_info_shape(cache) -> None:
    src = LocalSource(source_context(cache, "local"))
    info = await src.backend_info()
    assert info == {"backend": "local", "identity": {}, "is_remote": False}
