"""Compare-and-set on ``app_settings``: the one-server claim on managed agents is taken and kept
only if the row is still what the writer last saw."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, tzinfo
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


async def test_renewals_in_one_clock_tick_still_change_the_row(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Stopped(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Stopped:
            return cls(2026, 1, 1, tzinfo=tz)

    monkeypatch.setattr("notesmcp.cache._app_settings.datetime", Stopped)
    await cache.set_app_setting("claim", "A")
    seen = await cache.get_app_setting_row("claim")
    for _ in range(3):
        assert await cache.stamp_app_setting("claim", "A")
        assert not await cache.set_app_setting_if_unchanged("claim", "B", expected=seen)
