"""Stored allowlists are read as the gate compares them; an entry that can never match is named.

IPs must be an address or CIDR. Origins saved before Settings normalized them
("https://Notes.Example.com/") are read in the browser's form, or they lock that origin out.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security.settings_store import AppSettingsStore
from tests.databases import make_cache


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _store(cache: UnifiedCache, key: str, value: str) -> None:
    async with cache.connect() as conn:
        await conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, 'now')",
            (key, value),
        )


async def _store_ips(cache: UnifiedCache, value: str) -> None:
    await _store(cache, "allowed_ips", value)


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


async def test_an_origin_saved_before_normalizing_is_read_as_the_browser_sends_it(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture
) -> None:
    await _store(
        cache,
        "allowed_origins",
        "https://Notes.Example.com/,http://lan:8765,https://notes.example.com",
    )
    with caplog.at_level(logging.WARNING, logger="notesmcp.security.settings_store"):
        snap = await AppSettingsStore(cache=cache).snapshot()
    assert snap.allowed_origins == ("https://notes.example.com", "http://lan:8765")
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_an_origin_that_is_no_website_is_kept_and_named(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture
) -> None:
    # Kept, so a list of only bad entries never turns into "every origin is allowed".
    await _store(cache, "allowed_origins", "notes.example.com")
    with caplog.at_level(logging.WARNING, logger="notesmcp.security.settings_store"):
        snap = await AppSettingsStore(cache=cache).snapshot()
    assert snap.allowed_origins == ("notes.example.com",)
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "notes.example.com" in warning.getMessage()
