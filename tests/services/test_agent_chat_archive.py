"""Any chat can be archived and restored; a message for the person brings it back."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.services import agent_chat_views, agent_chats
from tests.aggregators import agg_for
from tests.databases import make_cache

NOW = "2026-12-13T10:00:00+00:00"
LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "archive.db"))
    await c.open()
    await c.migrate()
    for prefix, name in (("plan", "Planner"), ("code", "Coder")):
        await messaging.register(c, prefix=prefix, display_name=name)
    yield c
    await c.close()


@pytest.fixture
def wake() -> WakeRegistry:
    return WakeRegistry()


async def _archived_ids(cache: UnifiedCache) -> list[str]:
    return [c.id for c in (await agent_chat_views.list_chats(agg_for(cache))).archived]


@pytest.mark.parametrize("kind", ["direct", "pair"])
async def test_a_direct_or_pair_chat_can_be_archived_and_restored(
    cache: UnifiedCache, kind: str
) -> None:
    if kind == "direct":
        chat = await cache.agents.ensure_direct_chat("plan", now=NOW)
    else:
        chat = await cache.agents.ensure_pair_chat("code", "plan", mode="auto", now=NOW)
    await agent_chats.change_chat(agg_for(cache), chat.id, archived=True)
    assert await _archived_ids(cache) == [chat.id]
    await agent_chats.change_chat(agg_for(cache), chat.id, archived=False)
    assert await _archived_ids(cache) == []


async def test_a_conversation_is_renamed_but_a_chat_between_two_agents_is_not(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    direct = await cache.agents.ensure_direct_chat("plan", now=NOW)
    await agent_chats.change_chat(agg_for(cache), direct.id, name="Mine")
    renamed = await cache.agents.get_chat(direct.id)
    assert renamed is not None and renamed.name == "Mine"
    await messaging.register(cache, prefix="plan", display_name="Plan")
    await messaging.register(cache, prefix="code", display_name="Code")
    sent = await messaging.send(cache, wake, from_prefix="plan", to_prefix="code", body="hi")
    pair = await cache.agents.get_chat_row(sent.id)
    assert pair is not None and pair.chat_id is not None
    with pytest.raises(ValidationError) as caught:
        await agent_chats.change_chat(agg_for(cache), pair.chat_id, name="Ours")
    assert caught.value.details()["field"] == "name"


async def test_an_answer_to_the_person_brings_an_archived_chat_back(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat = await cache.agents.ensure_direct_chat("plan", now=NOW)
    await agent_chats.change_chat(agg_for(cache), chat.id, archived=True)
    await messaging.send_post(
        cache, wake, from_prefix="plan", to_prefixes=[LOCAL], body="done", chat_id=chat.id
    )
    assert await _archived_ids(cache) == []


async def test_a_message_held_for_approval_brings_an_archived_chat_back(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat = await cache.agents.ensure_pair_chat("code", "plan", mode="approve", now=NOW)
    await agent_chats.change_chat(agg_for(cache), chat.id, archived=True)
    sent = await messaging.send_post(
        cache, wake, from_prefix="plan", to_prefixes=["code"], body="hi"
    )
    assert sent.held == "approval"
    assert await _archived_ids(cache) == []


async def test_agents_talking_among_themselves_leave_it_archived(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat = await cache.agents.ensure_pair_chat("code", "plan", mode="auto", now=NOW)
    await agent_chats.change_chat(agg_for(cache), chat.id, archived=True)
    await messaging.send_post(cache, wake, from_prefix="plan", to_prefixes=["code"], body="hi")
    assert await _archived_ids(cache) == [chat.id]


async def test_an_archived_direct_chat_leaves_the_list_and_is_counted(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat = await cache.agents.ensure_direct_chat("plan", now=NOW)
    await messaging.send_post(
        cache, wake, from_prefix=LOCAL, to_prefixes=["plan"], body="hi", chat_id=chat.id
    )
    await agent_chats.change_chat(agg_for(cache), chat.id, archived=True)
    found = await agent_chat_views.list_chats(agg_for(cache))
    shown = [c.id for c in found.recent + found.older]
    assert chat.id not in shown
    assert [c.id for c in found.archived] == [chat.id]
