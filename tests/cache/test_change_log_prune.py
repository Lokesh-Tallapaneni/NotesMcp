"""The change log drops entries older than 90 days, and keeps newer ones."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.bootstrap import build_service
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings


@pytest.fixture
async def cache() -> AsyncIterator[UnifiedCache]:
    c = UnifiedCache(path=":memory:")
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


async def _backdate(cache: UnifiedCache, item: str, days: int) -> None:
    async with cache.connect() as conn:
        await conn.execute(
            "UPDATE item_changes SET at = ? WHERE item_id = ?",
            ((datetime.now(UTC) - timedelta(days=days)).isoformat(), item),
        )


async def _items(cache: UnifiedCache) -> set[str]:
    async with cache.connect() as conn, conn.execute("SELECT item_id FROM item_changes") as cur:
        return {str(r["item_id"]) async for r in cur}


async def test_old_entries_go_on_the_next_prune_and_recent_ones_stay(cache: UnifiedCache) -> None:
    await _log(cache, "old")
    await _log(cache, "recent")
    await _backdate(cache, "old", 91)
    await _backdate(cache, "recent", 89)
    for n in range(200):  # a prune runs every 200th write
        await _log(cache, f"filler{n}")
    kept = await _items(cache)
    assert "old" not in kept
    assert "recent" in kept


async def test_an_old_agent_change_nobody_reviewed_is_kept(cache: UnifiedCache) -> None:
    for item in ("agent-unreviewed", "agent-reviewed"):
        await cache.record_item_change(
            item_id=item,
            op="update_item",
            actor_prefix="a",
            actor_label="agent",
            request_id=None,
            by_agent=True,
            diff={"title": ["before", "after"]},
        )
    async with cache.connect() as conn:
        await conn.execute(
            "UPDATE item_changes SET reviewed_at = ? WHERE item_id = 'agent-reviewed'",
            (datetime.now(UTC).isoformat(),),
        )
    await _backdate(cache, "agent-unreviewed", 120)
    await _backdate(cache, "agent-reviewed", 120)
    for n in range(200):
        await _log(cache, f"filler{n}")
    kept = await _items(cache)
    assert "agent-unreviewed" in kept
    assert "agent-reviewed" not in kept


async def test_nothing_is_pruned_before_the_200th_write(cache: UnifiedCache) -> None:
    await _log(cache, "old")
    await _backdate(cache, "old", 400)
    await _log(cache, "next")
    assert "old" in await _items(cache)


async def test_starting_the_server_prunes_even_after_few_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    monkeypatch.setenv("NOTESMCP_SOURCES", "local")
    first = UnifiedCache(path=str(tmp_path / "notes.db"))
    await first.open()
    await first.migrate()
    await _log(first, "old")
    await _backdate(first, "old", 91)
    await first.close()
    svc, _ = await build_service(Settings(sqlite_path=tmp_path / "notes.db"))
    try:
        assert "old" not in await _items(svc.cache)
    finally:
        await svc.close_adapter()


async def test_who_created_an_item_outlives_the_prune(cache: UnifiedCache) -> None:
    await cache.record_item_change(
        item_id="made",
        op="add_item",
        actor_prefix="k",
        actor_label="my phone",
        request_id=None,
        by_agent=False,
    )
    await _backdate(cache, "made", 400)
    await cache.prune_change_log()
    assert (await cache.get_creators_by_ids(["made"]))["made"]["actor"] == "my phone"
