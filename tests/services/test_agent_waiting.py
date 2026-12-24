"""What an idle managed agent is waiting for: an agent it asked, or the person's approval."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.clock import utc_now
from notesmcp.services import agent_chat_views, agent_chats
from notesmcp.services._agent_reads import waiting_text
from tests.aggregators import agg_for
from tests.databases import make_cache

NOW = "2026-12-13T10:00:00+00:00"
LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "waiting.db"))
    await c.open()
    await c.migrate()
    for prefix, name in (("plan", "Planner"), ("code", "Coder"), ("test", "Tester")):
        await messaging.register(c, prefix=prefix, display_name=name)
    yield c
    await c.close()


@pytest.fixture
def wake() -> WakeRegistry:
    return WakeRegistry()


async def _ask(
    cache: UnifiedCache, wake: WakeRegistry, group: str, to: str, *, reply_to: str | None = None
) -> str:
    sent = await messaging.send_post(
        cache, wake, from_prefix="plan", to_prefixes=[to], body="what is in your folder?",
        reply_to=reply_to, chat_id=group,
    )  # fmt: skip
    return sent.messages[0].id


@pytest.fixture
async def group(cache: UnifiedCache) -> str:
    chat = await cache.agents.create_group_chat(
        "Launch", ["plan", "code", "test"], mode="auto", now=NOW
    )
    return chat.id


async def test_an_unanswered_question_is_what_the_asker_waits_for(
    cache: UnifiedCache, wake: WakeRegistry, group: str
) -> None:
    await _ask(cache, wake, group, "code")
    assert await waiting_text(cache, "plan", now=utc_now()) == "Waiting for Coder"


async def test_questions_to_two_agents_name_both(
    cache: UnifiedCache, wake: WakeRegistry, group: str
) -> None:
    await _ask(cache, wake, group, "code")
    await _ask(cache, wake, group, "test")
    assert await waiting_text(cache, "plan", now=utc_now()) == "Waiting for Coder and Tester"


async def test_an_answer_ends_the_wait(cache: UnifiedCache, wake: WakeRegistry, group: str) -> None:
    await _ask(cache, wake, group, "code")
    await messaging.send_post(
        cache, wake, from_prefix="code", to_prefixes=["plan"], body="app.py", chat_id=group
    )
    assert await waiting_text(cache, "plan", now=utc_now()) is None


@pytest.mark.parametrize(
    ("outcome", "waiting"),
    [("held", "Waiting for Coder"), ("declined", "Waiting for Coder"), ("approved", None)],
)
async def test_only_an_answer_the_asker_gets_ends_the_wait(
    cache: UnifiedCache, wake: WakeRegistry, group: str, outcome: str, waiting: str | None
) -> None:
    await _ask(cache, wake, group, "code")
    await cache.agents.update_chat(group, mode="approve")
    answer = await messaging.send_post(
        cache, wake, from_prefix="code", to_prefixes=["plan"], body="app.py", chat_id=group
    )
    assert answer.held == "approval"
    if outcome == "declined":
        await agent_chats.decline(agg_for(cache), answer.messages[0].id)
    elif outcome == "approved":
        await agent_chats.approve(agg_for(cache), wake, [answer.messages[0].id])
    assert await waiting_text(cache, "plan", now=utc_now()) == waiting


async def test_a_declined_answer_leaves_the_question_open_for_the_next_one(
    cache: UnifiedCache, wake: WakeRegistry, group: str
) -> None:
    question = await _ask(cache, wake, group, "code")
    await cache.agents.update_chat(group, mode="approve")
    declined = await messaging.send_post(
        cache, wake, from_prefix="code", to_prefixes=["plan"], body="app.py", chat_id=group
    )
    await agent_chats.decline(agg_for(cache), declined.messages[0].id)
    await cache.agents.update_chat(group, mode="auto")
    again = await messaging.send_post(
        cache, wake, from_prefix="code", to_prefixes=["plan"], body="app.py, tests/", chat_id=group
    )
    row = await cache.agents.get_chat_row(again.messages[0].id)
    assert row is not None
    asked = await cache.agents.get_last_question(
        group, asker="plan", answerer="code", before_seq=row.seq
    )
    assert asked is not None and asked.id == question


async def test_a_reply_is_not_a_question(
    cache: UnifiedCache, wake: WakeRegistry, group: str
) -> None:
    sent = await messaging.send_post(
        cache, wake, from_prefix="code", to_prefixes=["plan"], body="done", chat_id=group
    )
    await _ask(cache, wake, group, "code", reply_to=sent.messages[0].id)
    assert await waiting_text(cache, "plan", now=utc_now()) is None


async def test_an_old_question_is_no_longer_waited_on(
    cache: UnifiedCache, wake: WakeRegistry, group: str
) -> None:
    await _ask(cache, wake, group, "code")
    later = datetime.now(UTC) + timedelta(hours=1)
    assert await waiting_text(cache, "plan", now=later) is None


async def test_held_messages_wait_for_the_persons_approval(
    cache: UnifiedCache, wake: WakeRegistry
) -> None:
    for to in ("code", "test"):
        sent = await messaging.send_post(
            cache, wake, from_prefix="plan", to_prefixes=[to], body="hi"
        )
        assert sent.held == "approval"
    assert await waiting_text(cache, "plan", now=utc_now()) == "Waiting for approval of 2 messages"


async def test_an_idle_managed_member_shows_what_it_waits_for(
    cache: UnifiedCache, wake: WakeRegistry, group: str
) -> None:
    agent = await cache.agents.add_managed_agent(
        agent_id="a1", name="Planner", runtime="claude", workdir="/w", permission_mode="edit",
        key_prefix="plan", settings={},
    )  # fmt: skip
    await cache.agents.update_managed_agent(agent.id, state="idle")
    await _ask(cache, wake, group, "code")
    summary = await agent_chat_views.get_chat_summary(agg_for(cache), group)
    [planner] = [m for m in summary.members if m.prefix == "plan"]
    assert (planner.state, planner.state_text) == ("idle", "Waiting for Coder")
    assert planner.waiting_for == "Waiting for Coder"
    coder = next(m for m in summary.members if m.prefix == "code")
    assert coder.waiting_for is None
