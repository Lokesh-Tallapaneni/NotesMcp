"""The chat list reads each kind of row once for every chat, not once per chat."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.services import agent_chat_search, agent_chat_views
from notesmcp.services.agent_chat_access import Agents
from tests.aggregators import agg_for
from tests.databases import make_cache

LOCAL = messaging.LOOPBACK_PREFIX
T = TypeVar("T")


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


async def _counted(cache: UnifiedCache, read: Callable[[], Awaitable[T]]) -> tuple[int, T]:
    """How many queries ``read`` runs, and what it answers."""
    real = cache._db.query
    count = 0

    def counting(sql: str, params: Any = ()) -> Any:
        nonlocal count
        count += 1
        return real(sql, params)

    cache._db.query = counting  # type: ignore[method-assign]
    try:
        found = await read()
    finally:
        cache._db.query = real  # type: ignore[method-assign]
    return count, found


async def _queries(cache: UnifiedCache) -> tuple[int, agent_chat_views.ChatList]:
    return await _counted(cache, lambda: agent_chat_views.list_chats(agg_for(cache)))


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
        [*page] = await cache.agents.list_chats(before=before, limit=1, archived=False)
        if not page:
            break
        seen.append(page[0].id)
        before = (page[0].last_activity_at, page[0].id)
    assert len(seen) == len(set(seen)) == 3


async def _idle_askers(cache: UnifiedCache, count: int, start: int = 0) -> None:
    """Idle managed agents that each asked a helper something it has not answered."""
    wake = WakeRegistry()
    await messaging.register(cache, prefix="helper", display_name="Helper")
    for n in range(start, start + count):
        prefix = f"asker{n}"
        await messaging.register(cache, prefix=prefix, display_name=f"Asker {n}")
        agent = await cache.agents.add_managed_agent(
            agent_id=f"ag{n}", name=f"Asker {n}", runtime="claude", workdir=".",
            permission_mode="read-only", key_prefix=prefix, settings={},
        )  # fmt: skip
        await cache.agents.update_managed_agent(agent.id, state="idle")
        await messaging.send_post(
            cache, wake, from_prefix=prefix, to_prefixes=["helper"], body=f"question {n}"
        )


@pytest.mark.usefixtures("agents_talk_without_approval")  # about query counts, not approval
async def test_loading_the_agents_reads_the_same_for_more_idle_agents(
    cache: UnifiedCache,
) -> None:
    await _idle_askers(cache, 2)
    few, before = await _counted(cache, lambda: Agents.load(cache))
    await _idle_askers(cache, 4, start=2)
    many, after = await _counted(cache, lambda: Agents.load(cache))
    assert len(after.managed) == len(before.managed) + 4
    assert after.member("asker5", "Asker 5").waiting_for == "Waiting for Helper"
    assert many == few


async def test_search_reads_the_same_for_more_chats(cache: UnifiedCache) -> None:
    await _chats(cache, 2)
    few, before = await _counted(
        cache, lambda: agent_chat_search.search_posts(agg_for(cache), "hello")
    )
    await _chats(cache, 6, start=2)
    many, after = await _counted(
        cache, lambda: agent_chat_search.search_posts(agg_for(cache), "hello")
    )
    assert len(after) == len(before) + 6
    assert {h.chat_title for h in after} >= {"Agent 7 · First conversation"}
    assert many == few
