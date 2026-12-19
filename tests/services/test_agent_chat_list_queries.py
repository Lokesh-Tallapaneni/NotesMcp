"""The chat list reads each kind of row once for every chat, not once per chat."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.services import agent_chat_views
from tests.databases import make_cache

LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "chats.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _chats(cache: UnifiedCache, count: int, start: int = 0) -> None:
    wake = WakeRegistry()
    for n in range(start, start + count):
        prefix = f"agent{n}"
        await messaging.register(cache, prefix=prefix, display_name=f"Agent {n}")
        await messaging.send_post(
            cache, wake, from_prefix=LOCAL, to_prefixes=[prefix], body=f"hello {n}"
        )
    if start == 0:
        team = await cache.agents.create_group_chat(
            "Team", ["agent0", "agent1"], mode="auto", now="2026-12-15T10:00Z"
        )
        await messaging.send_post(
            cache, wake, from_prefix=LOCAL, to_prefixes=["agent0", "agent1"], body="all of you",
            chat_id=team.id,
        )  # fmt: skip


async def _queries(cache: UnifiedCache) -> tuple[int, agent_chat_views.ChatList]:
    real = cache._db.query
    count = 0

    def counting(sql: str, params: Any = ()) -> Any:
        nonlocal count
        count += 1
        return real(sql, params)

    cache._db.query = counting  # type: ignore[method-assign]
    try:
        found = await agent_chat_views.list_chats(cache)
    finally:
        cache._db.query = real  # type: ignore[method-assign]
    return count, found


async def test_the_query_count_does_not_grow_with_the_chats(cache: UnifiedCache) -> None:
    await _chats(cache, 2)
    few, before = await _queries(cache)
    await _chats(cache, 6, start=2)
    many, after = await _queries(cache)
    rows = [*after.recent, *after.older]
    assert len(rows) == len([*before.recent, *before.older]) + 6
    assert {r.preview for r in rows} >= {"hello 7", "all of you"}
    assert many == few


async def test_chats_with_the_same_activity_time_page_without_loss(cache: UnifiedCache) -> None:
    for name in ("One", "Two", "Three"):
        await cache.agents.create_group_chat(name, [], mode="auto", now="2026-12-15T10:00Z")
    seen: list[str] = []
    before = None
    while True:
        [*page] = await cache.agents.list_chats(before=before, limit=1, include_archived=False)
        if not page:
            break
        seen.append(page[0].id)
        before = (page[0].last_activity_at, page[0].id)
    assert len(seen) == len(set(seen)) == 3
