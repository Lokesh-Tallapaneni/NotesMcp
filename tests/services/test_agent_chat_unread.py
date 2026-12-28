"""A chat is unread while it holds a message for the person they have not opened."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.services import agent_chat_views, agent_chats
from tests.aggregators import agg_for
from tests.databases import make_cache

LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "unread.db"))
    await c.open()
    await c.migrate()
    for prefix, name in (("plan", "Planner"), ("code", "Coder")):
        await messaging.register(c, prefix=prefix, display_name=name)
    yield c
    await c.close()


@pytest.fixture
def wake() -> WakeRegistry:
    return WakeRegistry()


async def _unread(cache: UnifiedCache) -> dict[str, bool]:
    found = await agent_chat_views.list_chats(agg_for(cache))
    return {c.title: c.unread for c in [*found.recent, *found.older]}


async def _planner(cache: UnifiedCache) -> agent_chat_views.ChatSummary:
    found = await agent_chat_views.list_chats(agg_for(cache))
    return next(c for c in [*found.recent, *found.older] if c.title == "Planner")


async def _ask_and_answer(cache: UnifiedCache, wake: WakeRegistry) -> str:
    asked = await messaging.send_post(
        cache, wake, from_prefix=LOCAL, to_prefixes=["plan"], body="status?"
    )
    await messaging.send_post(
        cache, wake, from_prefix="plan", to_prefixes=[LOCAL], body="done",
        reply_to=asked.messages[0].id,
    )  # fmt: skip
    assert asked.chat_id is not None
    return asked.chat_id


async def test_an_answer_for_the_person_makes_the_chat_unread_until_it_is_read(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _ask_and_answer(cache, wake)
    assert (await _unread(cache))["Planner"] is True
    await agent_chats.mark_read(agg_for(cache), chat_id)
    assert (await _unread(cache))["Planner"] is False


async def test_the_persons_own_message_does_not_make_a_chat_unread(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await messaging.send_post(cache, wake, from_prefix=LOCAL, to_prefixes=["plan"], body="hi")
    assert (await _unread(cache))["Planner"] is False


async def test_agents_talking_to_each_other_do_not_make_it_unread(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    pair = await cache.agents.ensure_pair_chat(
        "code", "plan", mode="auto", now="2026-12-14T10:00:00+00:00"
    )
    await messaging.send_post(cache, wake, from_prefix="code", to_prefixes=["plan"], body="ok?")
    assert pair.id
    assert (await _unread(cache))["Coder and Planner"] is False


async def test_a_new_answer_after_reading_makes_it_unread_again(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _ask_and_answer(cache, wake)
    await agent_chats.mark_read(agg_for(cache), chat_id)
    await messaging.send_post(cache, wake, from_prefix="plan", to_prefixes=[LOCAL], body="more")
    assert (await _unread(cache))["Planner"] is True


async def test_reading_leaves_the_message_unacked_for_any_inbox(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _ask_and_answer(cache, wake)
    await agent_chats.mark_read(agg_for(cache), chat_id)
    inbox = await messaging.recv(cache, wake, recipient_prefix=LOCAL)
    assert [m.body for m in inbox] == ["done"]


async def test_reading_a_chat_that_does_not_exist_is_not_found(cache: UnifiedCache) -> None:
    with pytest.raises(NotFoundError):
        await agent_chats.mark_read(agg_for(cache), "direct:nobody")


async def test_the_unread_answer_is_the_agents_answer_not_the_persons_later_message(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _ask_and_answer(cache, wake)
    answered = (await _planner(cache)).unread_answer
    assert answered is not None
    # The person writes again without opening the chat: the chat's latest post is now theirs.
    await messaging.send_post(cache, wake, from_prefix=LOCAL, to_prefixes=["plan"], body="and?")
    chat = await _planner(cache)
    assert chat.preview == "and?"
    assert chat.unread_answer == answered
    assert (answered.author, answered.preview) == ("Planner", "done")


async def test_a_read_chat_has_no_unread_answer(cache: UnifiedCache, wake: WakeRegistry) -> None:
    chat_id = await _ask_and_answer(cache, wake)
    await agent_chats.mark_read(agg_for(cache), chat_id)
    assert (await _planner(cache)).unread_answer is None


async def test_messages_the_person_has_read_free_their_place_under_the_pair_cap(
    cache: UnifiedCache, wake: WakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(messaging, "MAX_UNACKED_PER_PAIR", 2)
    chat_id = await _ask_and_answer(cache, wake)
    say = {"from_prefix": "plan", "to_prefixes": [LOCAL]}
    await messaging.send_post(cache, wake, body="more", **say)  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="pending_limit_exceeded"):
        await messaging.send_post(cache, wake, body="too many", **say)  # type: ignore[arg-type]
    await agent_chats.mark_read(agg_for(cache), chat_id)
    await messaging.send_post(cache, wake, body="after reading", **say)  # type: ignore[arg-type]


async def test_the_person_reading_a_pair_chat_does_not_free_the_agents_backlog(
    cache: UnifiedCache, wake: WakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Only the agent it was sent to can clear it.
    monkeypatch.setattr(messaging, "MAX_UNACKED_PER_PAIR", 1)
    pair = await cache.agents.ensure_pair_chat(
        "code", "plan", mode="auto", now="2026-12-14T10:00:00+00:00"
    )
    await messaging.send_post(cache, wake, from_prefix="code", to_prefixes=["plan"], body="ok?")
    await agent_chats.mark_read(agg_for(cache), pair.id)
    with pytest.raises(ValidationError, match="pending_limit_exceeded"):
        await messaging.send_post(cache, wake, from_prefix="code", to_prefixes=["plan"], body="?")
