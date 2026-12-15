"""Compare-and-set on ``app_settings``: the one-server claim on managed agents is taken and kept
only if the row is still what the writer last saw."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "settings.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_conditional_set_wins_only_against_the_row_it_read(cache: UnifiedCache) -> None:
    await cache.set_app_setting("claim", "A")
    seen = await cache.get_app_setting_row("claim")
    assert seen is not None and seen[0] == "A"
    assert await cache.stamp_app_setting("claim", "A")  # the holder renews after we read
    assert not await cache.set_app_setting_if_unchanged("claim", "B", expected=seen)
    assert await cache.get_app_setting("claim") == "A"
    fresh = await cache.get_app_setting_row("claim")
    assert fresh is not None
    assert await cache.set_app_setting_if_unchanged("claim", "B", expected=fresh)
    assert await cache.get_app_setting("claim") == "B"


async def test_a_stamp_fails_once_the_value_changed(cache: UnifiedCache) -> None:
    await cache.set_app_setting("claim", "A")
    await cache.set_app_setting("claim", "B")
    assert not await cache.stamp_app_setting("claim", "A")
    assert await cache.get_app_setting_row("missing") is None
