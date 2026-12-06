from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.local.source import LocalSource
from tests.providers._context import source_context


def test_local_has_empty_schema() -> None:
    assert LocalSource.CREDENTIAL_SCHEMA.source == "local"
    assert LocalSource.CREDENTIAL_SCHEMA.fields == ()


@pytest.mark.asyncio
async def test_local_from_credentials(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await LocalSource.from_context(source_context(cache, "local", Settings(), creds={}))
        assert src.name == "local"
    finally:
        await cache.close()
