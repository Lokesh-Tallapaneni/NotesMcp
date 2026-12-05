"""A stored IP allowlist entry that is not an address or CIDR is reported when settings load."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security.settings_store import AppSettingsStore


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = UnifiedCache(path=":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _store_ips(cache: UnifiedCache, value: str) -> None:
    async with cache.connect() as conn:
        await conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('allowed_ips', ?, 'now')",
            (value,),
        )


async def test_an_invalid_entry_is_logged_by_name(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture
) -> None:
    await _store_ips(cache, "10.0.0.0/8,10.0.0.300")
    with caplog.at_level(logging.WARNING, logger="notesmcp.security.settings_store"):
        snap = await AppSettingsStore(cache=cache).snapshot()
    assert snap.allowed_ips == ("10.0.0.0/8", "10.0.0.300")
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "10.0.0.300" in warnings[0].getMessage()


async def test_valid_entries_load_quietly(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture
) -> None:
    await _store_ips(cache, "10.0.0.0/8,192.0.2.7,2001:db8::/32")
    with caplog.at_level(logging.WARNING, logger="notesmcp.security.settings_store"):
        await AppSettingsStore(cache=cache).snapshot()
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
