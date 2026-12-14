"""Checkpoint keys start with the source and name the scope they cover."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.sources._budget import Checkpoint
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_scoped_checkpoint_is_cleared_with_its_source_only(cache: UnifiedCache) -> None:
    for source, scope in [("azure", "org/proj"), ("azurex", "other")]:
        await Checkpoint(cache.get_source_store(source), scope).advance("2026-06-01T00:00:00Z")
    assert await cache.get_sync_checkpoint("azure:org/proj") == "2026-06-01T00:00:00Z"
    await cache.clear_sync_checkpoints("azure")
    assert await Checkpoint(cache.get_source_store("azure"), "org/proj").get() is None
    other = Checkpoint(cache.get_source_store("azurex"), "other")
    assert await other.get() == "2026-06-01T00:00:00Z"
