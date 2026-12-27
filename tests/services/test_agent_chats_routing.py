"""Which chat a message lands in, who an owner's post reaches, and when a message is held."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents import chat_routing, messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.services import _agent_reads, agent_chats
from tests.aggregators import agg_for
from tests.databases import make_cache

NOW = "2026-12-13T10:00:00+00:00"
LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "routing.db"))
    await c.open()
    await c.migrate()
    for prefix, name in (("amy", "Builder"), ("zed", "Build"), ("bob", "Planner")):
        await messaging.register(c, prefix=prefix, display_name=name)
    await c.insert_api_key(
        prefix="phone1", secret_sha256=b"x" * 32, label="phone", created_at=NOW,
        scope="admin", expires_at=None, kind="person",
    )  # fmt: skip
    yield c
    await c.close()


@pytest.fixture
def wake() -> WakeRegistry:
    return WakeRegistry()


async def _group(cache: UnifiedCache, mode: str = "approve") -> str:
    chat = await cache.agents.create_group_chat("Team", ["amy", "zed", "bob"], mode=mode, now=NOW)
    return chat.id


async def _recipients(cache: UnifiedCache, post_id: str) -> list[str]:
    msg = await cache.agents.get_chat_message(post_id)
    assert msg is not None
    [post] = [
        p
        for p in await cache.agents.list_chat_posts(msg.chat_id, before=None, limit=50)
        if p.post_id == post_id
    ]
    return sorted(m.to_prefix for m in post.messages)


async def test_untagged_owner_post_in_group_goes_to_every_agent(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _group(cache)
    post = await agent_chats.post_from_owner(
        agg_for(cache), wake, owner_prefix=LOCAL, chat_id=chat_id, body="hello all", reply_to=None
    )
    assert await _recipients(cache, post.post_id) == ["amy", "bob", "zed"]


async def test_mention_addresses_only_that_agent(cache: UnifiedCache, wake: WakeRegistry) -> None:
    chat_id = await _group(cache)
    post = await agent_chats.post_from_owner(
        agg_for(cache),
        wake,
        owner_prefix=LOCAL,
        chat_id=chat_id,
        body="@Planner plan it",
        reply_to=None,
    )
    assert await _recipients(cache, post.post_id) == ["bob"]
    assert post.mentions == ["bob"]


async def test_mention_of_two_names_sharing_a_prefix_picks_the_longer() -> None:
    members = {"amy": "Builder", "zed": "Build"}
    assert chat_routing.parse_mentions("ask @builder now", members) == ["amy"]
    assert chat_routing.parse_mentions("ask @Build now", members) == ["zed"]
    assert chat_routing.parse_mentions("@all go", members) == "all"
    assert chat_routing.parse_mentions("mail me@example.com", members) is None


def test_a_tag_reaches_one_agent_by_its_name_or_the_name_a_prompt_showed() -> None:
    members, shown = {"short": "A", "long": "A<<B"}, {"short": "A", "long": "A< <B"}
    for tag in ("@A<<B look", "@A< <B look"):
        assert chat_routing.parse_mentions(tag, members, also=shown) == ["long"]
    assert chat_routing.parse_mentions("@A look", members, also=shown) == ["short"]
    assert chat_routing.parse_mentions("@A and @A<<B", members, also=shown) == ["short", "long"]


async def test_reply_without_tag_addresses_the_author(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _group(cache, mode="auto")
    [from_zed] = (
        await messaging.send_post(
            cache, wake, from_prefix="zed", to_prefixes=[LOCAL], body="done", chat_id=chat_id
        )
    ).messages
    post = await agent_chats.post_from_owner(
        agg_for(cache),
        wake,
        owner_prefix=LOCAL,
        chat_id=chat_id,
        body="thanks",
        reply_to=from_zed.id,
    )
    assert await _recipients(cache, post.post_id) == ["zed"]


async def test_owner_posts_are_never_held_even_in_approve_chat(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _group(cache, mode="approve")
    post = await agent_chats.post_from_owner(
        agg_for(cache), wake, owner_prefix=LOCAL, chat_id=chat_id, body="@Planner go", reply_to=None
    )
    assert post.held is None
    assert await cache.agents.count_held() == 0


async def test_owner_post_clears_the_chat_pause(cache: UnifiedCache, wake: WakeRegistry) -> None:
    chat_id = await _group(cache, mode="auto")
    await cache.agents.update_chat(chat_id, reply_count=20, paused_at=NOW)
    await agent_chats.post_from_owner(
        agg_for(cache), wake, owner_prefix=LOCAL, chat_id=chat_id, body="carry on", reply_to=None
    )
    chat = await cache.agents.get_chat(chat_id)
    assert chat is not None
    assert (chat.reply_count, chat.paused_at) == (0, None)


async def test_agent_send_with_chat_param_uses_it(cache: UnifiedCache, wake: WakeRegistry) -> None:
    chat_id = await _group(cache, mode="auto")
    sent = await messaging.send_post(
        cache, wake, from_prefix="amy", to_prefixes=["zed"], body="hi", chat_id=chat_id
    )
    assert sent.chat_id == chat_id


async def test_agent_send_to_a_chat_it_is_not_in_is_refused(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat = await cache.agents.create_group_chat("Two", ["amy", "bob"], mode="auto", now=NOW)
    with pytest.raises(ValidationError):
        await messaging.send_post(
            cache, wake, from_prefix="amy", to_prefixes=["zed"], body="hi", chat_id=chat.id
        )


async def test_agent_send_uses_the_chat_its_turn_came_from(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _group(cache, mode="auto")
    asked = await agent_chats.post_from_owner(
        agg_for(cache),
        wake,
        owner_prefix=LOCAL,
        chat_id=chat_id,
        body="@Builder ask Build",
        reply_to=None,
    )
    agent = await cache.agents.add_managed_agent(
        agent_id="ag1", name="Builder", runtime="claude", workdir=".",
        permission_mode="read-only", key_prefix="amy", settings={},
    )  # fmt: skip
    await cache.agents.add_agent_turn(
        agent.id, message_id=asked.post_id, peer=LOCAL, attempt=1, prune_ended_before=NOW
    )
    sent = await messaging.send_post(
        cache, wake, from_prefix="amy", to_prefixes=["zed"], body="your view?"
    )
    assert sent.chat_id == chat_id


async def test_agent_send_outside_shared_chat_creates_pair_chat_in_approve(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    sent = await messaging.send_post(cache, wake, from_prefix="zed", to_prefixes=["amy"], body="hi")
    assert sent.chat_id == "pair:amy:zed"
    assert sent.held == "approval"
    assert await messaging.recv(cache, wake, recipient_prefix="amy") == []


async def test_send_status_reports_waiting_for_approval(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    sent = await messaging.send_post(cache, wake, from_prefix="zed", to_prefixes=["amy"], body="hi")
    assert await chat_routing.delivery_status(cache, sent) == "waiting_for_approval"
    direct = await messaging.send_post(
        cache, wake, from_prefix=LOCAL, to_prefixes=["amy"], body="hi"
    )
    assert direct.chat_id == "direct:amy"
    assert await chat_routing.delivery_status(cache, direct) == "delivered"


async def test_send_status_says_the_agent_waits_out_a_usage_limit(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await cache.agents.add_managed_agent(
        agent_id="ag-amy", name="Builder", runtime="claude", workdir=".",
        permission_mode="read-only", key_prefix="amy", settings={},
    )  # fmt: skip
    await cache.agents.update_managed_agent("ag-amy", state="limited")
    sent = await messaging.send_post(cache, wake, from_prefix=LOCAL, to_prefixes=["amy"], body="hi")
    assert await chat_routing.delivery_status(cache, sent) == "waiting_for_usage_limit"
    await cache.agents.update_managed_agent("ag-amy", state="idle")
    again = await messaging.send_post(
        cache, wake, from_prefix=LOCAL, to_prefixes=["amy"], body="yo"
    )
    assert await chat_routing.delivery_status(cache, again) == "delivered"


async def test_broadcast_is_held_per_pair_chat_in_approve(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    from notesmcp.services import agent_messaging as agents_service

    sent = await agents_service.broadcast(
        agg_for(cache), wake, from_prefix="zed", body="anyone?", publish_event=None
    )
    assert (sent.sent_to, sorted(sent.held)) == ([], ["amy", "bob"])
    assert await cache.agents.count_held() == 2
    assert await messaging.recv(cache, wake, recipient_prefix="amy") == []


async def test_phone_person_key_and_local_are_one_owner(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    from_local = await messaging.send_post(
        cache, wake, from_prefix=LOCAL, to_prefixes=["amy"], body="from the laptop"
    )
    from_phone = await messaging.send_post(
        cache, wake, from_prefix="phone1", to_prefixes=["amy"], body="from the phone"
    )
    assert from_local.chat_id == from_phone.chat_id == "direct:amy"
    assert await chat_routing.is_owner(cache, "phone1") is True
    assert await chat_routing.is_owner(cache, "amy") is False


async def test_messages_between_two_people_have_no_chat(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await messaging.register(cache, prefix="phone1", display_name="Phone")
    sent = await messaging.send_post(
        cache, wake, from_prefix=LOCAL, to_prefixes=["phone1"], body="note to self"
    )
    assert sent.chat_id is None


async def _reads_for_member_names(cache: UnifiedCache, members: list[str]) -> int:
    chat = await cache.agents.create_group_chat(f"G{len(members)}", members, mode="auto", now=NOW)
    reads = 0
    query = cache._db.query

    def counted(*args: object, **kwargs: object) -> object:
        nonlocal reads
        reads += 1
        return query(*args, **kwargs)  # type: ignore[arg-type]

    cache._db.query = counted  # type: ignore[method-assign]
    try:
        names = await _agent_reads.member_names(cache, chat.id)
    finally:
        cache._db.query = query  # type: ignore[method-assign]
    assert set(names) == set(members)
    return reads


async def test_member_names_reads_the_same_whatever_the_chat_size(cache: UnifiedCache) -> None:
    for n in range(6):
        await messaging.register(cache, prefix=f"m{n}", display_name=f"Member {n}")
    two = await _reads_for_member_names(cache, ["m0", "m1"])
    six = await _reads_for_member_names(cache, [f"m{n}" for n in range(6)])
    assert six == two


async def _post_picked(
    cache: UnifiedCache, wake: WakeRegistry, chat_id: str, body: str, picked: list[str]
) -> list[str]:
    post = await agent_chats.post_from_owner(
        agg_for(cache), wake, owner_prefix=LOCAL, chat_id=chat_id, body=body, reply_to=None,
        mentions=picked,
    )  # fmt: skip
    return await _recipients(cache, post.post_id)


async def test_an_agent_picked_from_the_menu_is_tagged_after_a_rename(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    chat_id = await _group(cache)
    await messaging.register(cache, prefix="bob", display_name="Strategist")
    assert await _post_picked(cache, wake, chat_id, "@Planner plan it", ["bob"]) == ["bob"]


async def test_picked_and_typed_tags_add_up(cache: UnifiedCache, wake: WakeRegistry) -> None:
    chat_id = await _group(cache)
    # Planner (bob) only picked, Builder (amy) only typed: losing either source changes the answer.
    body = "@Builder, sync up"
    assert await _post_picked(cache, wake, chat_id, body, ["bob"]) == ["amy", "bob"]


async def test_a_typed_all_still_reaches_everyone(cache: UnifiedCache, wake: WakeRegistry) -> None:
    chat_id = await _group(cache)
    assert await _post_picked(cache, wake, chat_id, "@all and @Planner", ["bob"]) == [
        "amy", "bob", "zed",
    ]  # fmt: skip


async def test_a_pick_outside_the_chat_is_refused(cache: UnifiedCache, wake: WakeRegistry) -> None:
    chat_id = await _group(cache)
    await messaging.register(cache, prefix="eve", display_name="Outsider")
    with pytest.raises(ValidationError, match="Outsider is not in this conversation"):
        await _post_picked(cache, wake, chat_id, "@Outsider hi", ["eve"])
