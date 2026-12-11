from __future__ import annotations

import pytest

from notesmcp.aggregator.build import build_sources
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


@pytest.mark.asyncio
async def test_registry_builds_local_source(tmp_path) -> None:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key=None)
    try:
        sources = await build_sources(
            names=["local"], cache=cache, settings=Settings(), credential_store=store
        )
    finally:
        await cache.close()
    assert "local" in sources
    assert sources["local"].name == "local"


@pytest.mark.asyncio
async def test_registry_unknown_source_raises(tmp_path) -> None:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key=None)
    try:
        with pytest.raises(ConfigError):
            await build_sources(
                names=["nonexistent"], cache=cache, settings=Settings(), credential_store=store
            )
    finally:
        await cache.close()
