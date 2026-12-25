"""The person approves, edits or declines agents' messages, and edits or removes queued ones."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ConflictError, ValidationError
from notesmcp.services import agent_chats
from tests.aggregators import agg_for
from tests.databases import make_cache

NOW = "2026-12-13T10:00:00+00:00"
LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "approvals.db"))
    await c.open()
    await c.migrate()
    for prefix, name in (("amy", "Builder"), ("zed", "Reviewer")):
        await messaging.register(c, prefix=prefix, display_name=name)
    yield c
    await c.close()


@pytest.fixture
def wake() -> WakeRegistry:
    return WakeRegistry()


async def _held(
    cache: UnifiedCache, wake: WakeRegistry, body: str = "please review"
) -> messaging.Message:
    sent = await messaging.send_post(cache, wake, from_prefix="amy", to_prefixes=["zed"], body=body)
    assert sent.held == "approval"
    return sent.messages[0]


async def _wakes(wake: WakeRegistry, prefix: str, action: Callable[[], Awaitable[None]]) -> bool:
    """Whether ``action`` wakes a receiver already waiting for ``prefix``."""
    async with wake.waiting(prefix) as event:
        waiter = asyncio.create_task(event.wait())
        await asyncio.sleep(0)
        await action()
        try:
            await asyncio.wait_for(waiter, 0.5)
        except TimeoutError:
            return False
        return True


async def _inbox(cache: UnifiedCache, wake: WakeRegistry, prefix: str) -> list[str]:
    return [m.body for m in await messaging.recv(cache, wake, recipient_prefix=prefix)]


async def test_approve_delivers_and_wakes(cache: UnifiedCache, wake: WakeRegistry) -> None:
    held = await _held(cache, wake)
    assert await _wakes(wake, "zed", lambda: agent_chats.approve(agg_for(cache), wake, [held.id]))
    assert await _inbox(cache, wake, "zed") == ["please review"]
    assert await cache.agents.count_held() == 0


async def test_approving_twice_is_a_conflict(cache: UnifiedCache, wake: WakeRegistry) -> None:
    held = await _held(cache, wake)
    await agent_chats.approve(agg_for(cache), wake, [held.id])
    with pytest.raises(ConflictError):
        await agent_chats.approve(agg_for(cache), wake, [held.id])


async def test_edit_and_send_delivers_the_new_text(cache: UnifiedCache, wake: WakeRegistry) -> None:
    held = await _held(cache, wake)
    await agent_chats.edit_and_send(agg_for(cache), wake, held.id, "please review the tests too")
    assert await _inbox(cache, wake, "zed") == ["please review the tests too"]
    row = await cache.agents.get_chat_message(held.id)
    assert row is not None and row.edited_by == "person"


async def test_decline_sends_a_notice_that_does_not_wake_the_agent(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    held = await _held(cache, wake)
    assert not await _wakes(wake, "amy", lambda: agent_chats.decline(agg_for(cache), held.id))
    assert await _inbox(cache, wake, "zed") == []
    [notice] = await messaging.recv(cache, wake, recipient_prefix="amy")
    assert notice.body == "The person did not send your message to Reviewer."
    row = await cache.agents.get_chat_message(notice.id)
    assert row is not None and row.notice is True and row.chat_id == "pair:amy:zed"


async def test_switch_to_auto_with_send_waiting_releases_held(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _held(cache, wake)
    await agent_chats.set_mode(agg_for(cache), wake, "pair:amy:zed", "auto", send_waiting=True)
    assert await _inbox(cache, wake, "zed") == ["please review"]
    chat = await cache.agents.get_chat("pair:amy:zed")
    assert chat is not None and chat.mode == "auto"


async def test_switch_to_auto_keeping_waiting_leaves_them_held(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await _held(cache, wake)
    await agent_chats.set_mode(agg_for(cache), wake, "pair:amy:zed", "auto", send_waiting=False)
    assert await _inbox(cache, wake, "zed") == []
    assert await cache.agents.count_held() == 1


async def _queued(cache: UnifiedCache, wake: WakeRegistry) -> messaging.Message:
    return await messaging.send(cache, wake, from_prefix=LOCAL, to_prefix="amy", body="first")


async def _pick_up(cache: UnifiedCache, message_id: str) -> None:
    agent = await cache.agents.add_managed_agent(
        agent_id="ag1", name="Builder", runtime="claude", workdir=".",
        permission_mode="read-only", key_prefix="amy", settings={},
    )  # fmt: skip
    await cache.agents.add_agent_turn(agent.id, message_id=message_id, peer=LOCAL, attempt=1)


async def test_edit_queued_before_pickup_changes_what_the_agent_reads(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    queued = await _queued(cache, wake)
    await agent_chats.edit_queued(agg_for(cache), queued.id, "first, and the second thing")
    assert await _inbox(cache, wake, "amy") == ["first, and the second thing"]


async def test_edit_queued_after_pickup_is_409(cache: UnifiedCache, wake: WakeRegistry) -> None:
    queued = await _queued(cache, wake)
    await _pick_up(cache, queued.id)
    with pytest.raises(ConflictError):
        await agent_chats.edit_queued(agg_for(cache), queued.id, "too late")
    assert await _inbox(cache, wake, "amy") == ["first"]


async def test_remove_queued_after_pickup_is_409(cache: UnifiedCache, wake: WakeRegistry) -> None:
    queued = await _queued(cache, wake)
    await _pick_up(cache, queued.id)
    with pytest.raises(ConflictError):
        await agent_chats.remove_queued(agg_for(cache), queued.id)


async def test_remove_queued_before_pickup_removes_it(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    queued = await _queued(cache, wake)
    await agent_chats.remove_queued(agg_for(cache), queued.id)
    assert await _inbox(cache, wake, "amy") == []
    assert await cache.agents.get_chat_message(queued.id) is None


async def _to_both(cache: UnifiedCache, wake: WakeRegistry) -> list[str]:
    """One message from the person to amy and zed in a group: two inbox rows, one post."""
    chat = await agent_chats.create_group(agg_for(cache), name="Team", members=["amy", "zed"])
    sent = await messaging.send_post(
        cache, wake, from_prefix=LOCAL, to_prefixes=["amy", "zed"], body="@all do X",
        chat_id=chat.id,
    )  # fmt: skip
    return [m.id for m in sent.messages]


async def test_editing_a_message_to_two_agents_changes_both_copies(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    ids = await _to_both(cache, wake)
    await agent_chats.edit_queued(agg_for(cache), ids[0], "do Y")
    assert await _inbox(cache, wake, "amy") == ["do Y"]
    assert await _inbox(cache, wake, "zed") == ["do Y"]


async def test_removing_a_message_to_two_agents_removes_both_copies(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    ids = await _to_both(cache, wake)
    await agent_chats.remove_queued(agg_for(cache), ids[0])
    assert await _inbox(cache, wake, "amy") == []
    assert await _inbox(cache, wake, "zed") == []


async def test_once_one_agent_started_neither_copy_changes(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    ids = await _to_both(cache, wake)
    await _pick_up(cache, ids[1])
    with pytest.raises(ConflictError):
        await agent_chats.edit_queued(agg_for(cache), ids[0], "do Y")
    assert await _inbox(cache, wake, "amy") == ["@all do X"]


async def test_only_the_persons_own_queued_messages_can_be_edited(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    from_agent = await messaging.send(cache, wake, from_prefix="amy", to_prefix=LOCAL, body="x")
    with pytest.raises(ConflictError):
        await agent_chats.edit_queued(agg_for(cache), from_agent.id, "changed")


async def test_chat_writes_announce_a_chat_event(cache: UnifiedCache, wake: WakeRegistry) -> None:
    seen: list[dict[str, object]] = []

    async def publish(event: dict[str, object]) -> None:
        seen.append(event)

    held = await messaging.send_post(
        cache, wake, from_prefix="amy", to_prefixes=["zed"], body="ship?", publish_event=publish
    )
    chat_id = held.chat_id
    await agent_chats.approve(agg_for(cache), wake, [held.messages[0].id], publish_event=publish)
    await agent_chats.set_mode(
        agg_for(cache), wake, chat_id, "auto", send_waiting=False, publish_event=publish
    )
    await cache.agents.ensure_direct_chat("amy", now=NOW)
    queued = await agent_chats.post_from_owner(
        agg_for(cache), wake, owner_prefix=LOCAL, chat_id="direct:amy", body="later", reply_to=None,
        publish_event=publish,
    )  # fmt: skip
    await agent_chats.remove_queued(agg_for(cache), queued.messages[0].id, publish_event=publish)
    changes = [(e["chat"], e["change"]) for e in seen if e["type"] == "agent_chat"]
    assert changes == [
        (chat_id, "held"), (chat_id, "held"), (chat_id, "mode"),
        ("direct:amy", "post"), ("direct:amy", "post"),
    ]  # fmt: skip


async def test_a_declined_message_frees_its_place_under_the_pair_cap(
    cache: UnifiedCache, wake: WakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A declined row is never delivered or acked, so counting it closed the pair for good.
    monkeypatch.setattr(messaging, "MAX_UNACKED_PER_PAIR", 2)
    for i in range(2):
        await agent_chats.decline(
            agg_for(cache), (await _held(cache, wake, f"please look at {i}")).id
        )
    again = await _held(cache, wake)
    assert again.body == "please review"


async def test_a_decline_whose_notice_cannot_be_stored_keeps_the_message_waiting(
    cache: UnifiedCache, wake: WakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The agent has as many unread lines from the person as the cap allows.
    monkeypatch.setattr(messaging, "MAX_UNACKED_PER_PAIR", 1)
    await messaging.send_post(cache, wake, from_prefix=LOCAL, to_prefixes=["amy"], body="hi")
    held = await _held(cache, wake)
    with pytest.raises(ValidationError, match="pending_limit_exceeded"):
        await agent_chats.decline(agg_for(cache), held.id, reason="not now")
    row = await cache.agents.get_chat_message(held.id)
    assert row is not None and row.held == "approval"
    assert await _inbox(cache, wake, "amy") == ["hi"]


async def test_a_message_waiting_for_approval_still_counts_under_the_cap(
    cache: UnifiedCache, wake: WakeRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    # It may still be sent, and the cap keeps one agent from filling the person's queue.
    monkeypatch.setattr(messaging, "MAX_UNACKED_PER_PAIR", 2)
    for i in range(2):
        await _held(cache, wake, f"please look at {i}")
    with pytest.raises(ValidationError, match="pending_limit_exceeded"):
        await _held(cache, wake)


async def test_old_declined_messages_are_pruned_like_read_ones(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    declined = await _held(cache, wake)
    await agent_chats.decline(agg_for(cache), declined.id)
    later = datetime.now(UTC) + messaging.ACKED_MESSAGE_RETENTION + timedelta(days=1)
    assert await messaging.prune_messages(cache, now=later) == 1
    assert await cache.agents.get_chat_message(declined.id) is None


async def test_once_an_agent_received_a_message_it_cannot_be_edited_or_taken_back(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    queued = await _queued(cache, wake)
    assert await _inbox(cache, wake, "amy") == ["first"]
    with pytest.raises(ConflictError):
        await agent_chats.edit_queued(agg_for(cache), queued.id, "too late")
    with pytest.raises(ConflictError):
        await agent_chats.remove_queued(agg_for(cache), queued.id)
    assert await _inbox(cache, wake, "amy") == ["first"]


async def test_a_received_message_cannot_be_edited(cache: UnifiedCache, wake: WakeRegistry) -> None:
    queued = await _queued(cache, wake)
    assert [m.id for m in await messaging.recv(cache, wake, recipient_prefix="amy")] == [queued.id]
    with pytest.raises(ConflictError):
        await agent_chats.edit_queued(agg_for(cache), queued.id, "too late")


async def test_reading_the_thread_delivers_only_what_was_sent_to_the_reader(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    queued = await _queued(cache, wake)
    # The sender reading its own thread is not the agent reading the message.
    await messaging.list_messages(cache, prefix=LOCAL, with_prefix="amy")
    await agent_chats.edit_queued(agg_for(cache), queued.id, "still mine to change")
    await messaging.list_messages(cache, prefix="amy", with_prefix=LOCAL)
    with pytest.raises(ConflictError):
        await agent_chats.edit_queued(agg_for(cache), queued.id, "too late")


async def test_a_received_message_reads_as_read(cache: UnifiedCache, wake: WakeRegistry) -> None:
    queued = await _queued(cache, wake)
    await _inbox(cache, wake, "amy")
    row = await cache.agents.get_chat_message(queued.id)
    assert row is not None and row.delivered_at is not None
    status = agent_chats.message_status(
        row, turn=None, agent_state=None, chat_paused=False, replied=False
    )
    assert status.kind == "read"


async def test_a_decline_reason_reaches_the_sending_agent(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    held = await _held(cache, wake)
    await agent_chats.decline(agg_for(cache), held.id, reason="  don't touch billing  ")
    [notice] = await messaging.recv(cache, wake, recipient_prefix="amy")
    assert notice.body == "The person did not send your message to Reviewer: don't touch billing"


async def test_a_blank_reason_is_no_reason(cache: UnifiedCache, wake: WakeRegistry) -> None:
    held = await _held(cache, wake)
    await agent_chats.decline(agg_for(cache), held.id, reason="   ")
    [notice] = await messaging.recv(cache, wake, recipient_prefix="amy")
    assert notice.body == "The person did not send your message to Reviewer."


async def test_a_too_long_reason_is_refused_and_nothing_changes(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    held = await _held(cache, wake)
    with pytest.raises(ValidationError) as caught:
        await agent_chats.decline(agg_for(cache), held.id, reason="x" * 501)
    assert caught.value.details()["field"] == "reason"
    assert await cache.agents.count_held() == 1


async def test_the_chat_list_carries_every_waiting_message_oldest_first(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    from notesmcp.services import agent_chat_views

    await messaging.register(cache, prefix="bob", display_name="Planner")
    first = await _held(cache, wake)
    later = await messaging.send_post(
        cache, wake, from_prefix="bob", to_prefixes=["zed"], body="a second one"
    )
    found = await agent_chat_views.list_chats(agg_for(cache))
    assert [(h.message_id, h.author, h.to, h.chat_title, h.body) for h in found.held] == [
        (first.id, "Builder", "Reviewer", "Builder and Reviewer", "please review"),
        (later.messages[0].id, "Planner", "Reviewer", "Planner and Reviewer", "a second one"),
    ]


async def _chat_events(
    cache: UnifiedCache, wake: WakeRegistry, from_prefix: str, to: list[str], body: str
) -> list[dict[str, object]]:
    seen: list[dict[str, object]] = []

    async def publish(event: dict[str, object]) -> None:
        seen.append(event)

    await messaging.send_post(
        cache, wake, from_prefix=from_prefix, to_prefixes=to, body=body, publish_event=publish
    )
    return [e for e in seen if e["type"] == "agent_chat"]


async def test_an_agents_answer_to_the_person_carries_a_notice(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    long = "Done: the build passes.\n\n" + "x" * 400
    [event] = await _chat_events(cache, wake, "amy", [LOCAL], long)
    notice = event["notify"]
    assert isinstance(notice, dict)
    assert notice["kind"] == "answer"
    assert notice["author"] == "Builder"
    assert notice["text"] == long[:200]
    assert isinstance(notice["post"], str)


async def test_a_message_held_for_approval_carries_a_notice_naming_who_it_is_for(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    [event] = await _chat_events(cache, wake, "amy", ["zed"], "please review")
    assert event["notify"] == {
        "post": event["notify"]["post"],  # type: ignore[index]
        "kind": "approval",
        "author": "Builder",
        "to": ["Reviewer"],
        "text": "please review",
    }


async def test_the_persons_own_message_and_auto_messages_between_agents_carry_none(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    await cache.agents.ensure_direct_chat("amy", now=NOW)
    mine = await _chat_events(cache, wake, LOCAL, ["amy"], "hello")
    [held] = await _chat_events(cache, wake, "amy", ["zed"], "ship?")
    await agent_chats.set_mode(agg_for(cache), wake, held["chat"], "auto", send_waiting=True)  # type: ignore[arg-type]
    between = await _chat_events(cache, wake, "zed", ["amy"], "looks good")
    assert [e.get("notify") for e in mine + between] == [None, None]


async def test_changing_a_groups_members_from_one_conversation_announces_every_one(
    cache: UnifiedCache,
) -> None:
    seen: list[dict[str, object]] = []

    async def publish(event: dict[str, object]) -> None:
        seen.append(event)

    first = await agent_chats.create_group(agg_for(cache), name="Team", members=["amy"])
    group_id = await cache.agents.get_chat_group(first.id)
    assert group_id is not None
    second = await cache.agents.create_group_conversation(group_id, title=None, now=NOW)
    assert second is not None
    await agent_chats.change_chat(
        agg_for(cache), first.id, members=["amy", "zed"], publish_event=publish
    )
    changed = {e["chat"] for e in seen if e["type"] == "agent_chat" and e["change"] == "details"}
    assert changed == {first.id, second.id}
