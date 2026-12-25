"""The chat list stays right past its cap and counts waiting messages without their bodies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.services import agent_chat_views
from tests.aggregators import agg_for
from tests.databases import make_cache

AGENTS = (("aa", "Ann"), ("bb", "Bo"), ("cc", "Cy"))


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "chats.db"))
    await c.open()
    await c.migrate()
    for prefix, name in AGENTS:
        await messaging.register(c, prefix=prefix, display_name=name)
    yield c
    await c.close()


async def test_a_direct_chat_past_the_cap_is_not_shown_as_a_new_empty_one(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the newest 500 chats, an agent's real direct chat came back as an empty
    "not started" row beside the list (S1-02); two is the cap here."""
    for n, (prefix, _) in enumerate(AGENTS):
        await cache.agents.ensure_direct_chat(prefix, now=f"2026-12-1{n}T10:00:00+00:00")
    monkeypatch.setattr(agent_chat_views, "MAX_CHATS", 2)
    listed = await agent_chat_views.list_chats(agg_for(cache))
    shown = [*listed.recent, *listed.older]
    empty = [c.id for c in shown if c.last_activity_at is None]
    assert empty == []
    # Not empty, and not hidden either: the oldest agent's direct chat is still on the list
    # (code review of #241: past the cap it was neither listed nor drawn).
    oldest = f"{agent_chat_views.DIRECT_PREFIX}{AGENTS[0][0]}"
    assert oldest in [c.id for c in shown]


async def test_a_chat_summary_counts_waiting_messages_without_reading_them(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every page of chats read every held message on the server, bodies of up to 64 KB, only
    to count them per chat (S1-03)."""
    chat = await cache.agents.ensure_pair_chat("aa", "bb", mode="approve", now="2026-12-10T10:00Z")
    for n in range(3):
        sent = await messaging.send_post(
            cache, WakeRegistry(), from_prefix="aa", to_prefixes=["bb"], body=f"hold {n}"
        )
        assert sent.held == "approval"

    async def no_bodies(chat_id: str | None) -> list[object]:
        raise AssertionError("a summary read the held messages to count them")

    monkeypatch.setattr(cache.agents, "list_held", no_bodies)
    assert (await agent_chat_views.get_chat_summary(agg_for(cache), chat.id)).waiting == 3
    page = await agent_chat_views._summaries(
        cache, await agent_chat_views.Agents.load(cache), [chat], None
    )
    assert page[0].waiting == 3
