"""The live-update listener hears only committed changes, and its failure never fails a write."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _log(cache: UnifiedCache, item: str) -> None:
    await cache.record_item_change(
        item_id=item,
        op="update_item",
        actor_prefix="k",
        actor_label="k",
        request_id=None,
        by_agent=False,
    )


async def test_a_failing_listener_does_not_fail_the_write(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(event: dict[str, Any]) -> None:
        raise RuntimeError("subscriber gone")

    cache.set_change_listener(broken)
    await _log(cache, "I1")
    async with cache.connect() as conn, conn.execute("SELECT item_id FROM item_changes") as cur:
        assert [r["item_id"] async for r in cur] == ["I1"]
    assert "change_listener_failed" in caplog.text


async def test_a_rolled_back_change_is_never_announced(cache: UnifiedCache) -> None:
    heard: list[str] = []
    cache.set_change_listener(lambda event: heard.append(event["item_id"]))
    async with cache.transaction(commit=False):
        await _log(cache, "lost")
    async with cache.transaction():
        await _log(cache, "kept")
    assert heard == ["kept"]
