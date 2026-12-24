"""Agents answering each other count hops; past the limit the next answer waits for the owner."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import chat_routing, messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.services import agent_chat_views
from tests.aggregators import agg_for
from tests.databases import make_cache

LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "hops.db"))
    await c.open()
    await c.migrate()
    for prefix in ("amy", "zed"):
        await messaging.register(c, prefix=prefix, display_name=prefix.title())
    yield c
    await c.close()


async def _say(
    cache: UnifiedCache, sender: str, to: str, reply_to: str | None, chat_id: str | None = None
) -> messaging.SentPost:
    return await messaging.send_post(
        cache, WakeRegistry(), from_prefix=sender, to_prefixes=[to], body=f"from {sender}",
        reply_to=reply_to, chat_id=chat_id,
    )  # fmt: skip


async def _hop(cache: UnifiedCache, message_id: str) -> int:
    row = await cache.agents.get_chat_message(message_id)
    assert row is not None
    return row.hop


async def _bounce(cache: UnifiedCache, times: int) -> list[messaging.SentPost]:
    """amy starts, then zed and amy answer each other ``times`` more times."""
    sent = [await _say(cache, "amy", "zed", None)]
    for i in range(times):
        sender, to = ("zed", "amy") if i % 2 == 0 else ("amy", "zed")
        sent.append(await _say(cache, sender, to, sent[-1].post_id))
    return sent


async def test_each_answer_between_agents_is_one_hop_further(cache: UnifiedCache) -> None:
    sent = await _bounce(cache, 3)
    assert [await _hop(cache, s.post_id) for s in sent] == [0, 1, 2, 3]


async def test_answers_up_to_the_limit_are_delivered(cache: UnifiedCache) -> None:
    sent = await _bounce(cache, messaging.MAX_HOPS)
    assert await _hop(cache, sent[-1].post_id) == messaging.MAX_HOPS
    assert [s.held for s in sent] == [None] * (messaging.MAX_HOPS + 1)


async def test_the_answer_past_the_limit_waits_for_the_owner(cache: UnifiedCache) -> None:
    sent = await _bounce(cache, messaging.MAX_HOPS + 1)
    assert sent[-1].held == "approval"
    assert await chat_routing.delivery_status(cache, sent[-1]) == "waiting_for_approval"
    recipient = sent[-1].messages[0].to_prefix
    assert sent[-1].post_id not in [
        m.id for m in await messaging.recv(cache, WakeRegistry(), recipient_prefix=recipient)
    ]


async def test_the_owners_message_starts_the_count_again(cache: UnifiedCache) -> None:
    sent = await _bounce(cache, messaging.MAX_HOPS)
    owner = await _say(cache, LOCAL, "amy", None)
    answer = await _say(cache, "amy", LOCAL, owner.post_id)
    onward = await _say(cache, "amy", "zed", sent[-1].post_id)
    assert (await _hop(cache, owner.post_id), await _hop(cache, answer.post_id)) == (0, 1)
    assert onward.held == "approval"


async def test_the_owners_reply_inside_a_long_chain_starts_at_zero(cache: UnifiedCache) -> None:
    sent = await _bounce(cache, messaging.MAX_HOPS)
    chat_id = sent[-1].chat_id
    owner = await _say(cache, LOCAL, "amy", sent[-1].post_id, chat_id=chat_id)
    answer = await _say(cache, "amy", "zed", owner.post_id, chat_id=chat_id)
    assert (await _hop(cache, owner.post_id), await _hop(cache, answer.post_id)) == (0, 1)
    assert answer.held is None


async def test_an_answer_to_the_owner_is_never_held(cache: UnifiedCache) -> None:
    sent = await _bounce(cache, messaging.MAX_HOPS + 1)
    to_owner = await _say(cache, "zed", LOCAL, sent[-2].post_id, chat_id=sent[-2].chat_id)
    assert to_owner.held is None


async def test_a_message_that_answers_nothing_starts_at_zero(cache: UnifiedCache) -> None:
    await _bounce(cache, messaging.MAX_HOPS)
    fresh = await _say(cache, "zed", "amy", None)
    assert (await _hop(cache, fresh.post_id), fresh.held) == (0, None)


async def test_the_queue_says_a_message_waits_because_of_the_hop_limit(cache: UnifiedCache) -> None:
    sent = await _bounce(cache, messaging.MAX_HOPS + 1)
    [held] = (await agent_chat_views.list_chats(agg_for(cache))).held
    post = await agent_chat_views.read_post(agg_for(cache), sent[-1].post_id)
    assert (held.message_id, held.hop_limit, post.hop_limit) == (sent[-1].post_id, True, True)


async def test_a_message_held_by_approve_each_is_not_a_hop_limit(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_pair_chat(
        "amy", "zed", mode="approve", now="2026-12-15T10:00:00+00:00"
    )
    sent = await _say(cache, "amy", "zed", None, chat_id=chat.id)
    [held] = (await agent_chat_views.list_chats(agg_for(cache))).held
    post = await agent_chat_views.read_post(agg_for(cache), sent.post_id)
    assert (sent.held, held.hop_limit, post.hop_limit) == ("approval", False, False)
