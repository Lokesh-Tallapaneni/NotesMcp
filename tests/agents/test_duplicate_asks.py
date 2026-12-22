"""An agent repeating the same message to the same agents within minutes is told, not sent."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import DuplicateAskError
from tests.databases import make_cache

LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "dupes.db"))
    await c.open()
    await c.migrate()
    for prefix, name in (("amy", "Builder"), ("zed", "Reviewer"), ("bob", "Planner")):
        await messaging.register(c, prefix=prefix, display_name=name)
    yield c
    await c.close()


async def _say(
    cache: UnifiedCache,
    sender: str,
    to: list[str],
    body: str,
    *,
    reply_to: str | None = None,
    chat_id: str | None = None,
) -> messaging.SentPost:
    return await messaging.send_post(
        cache, WakeRegistry(), from_prefix=sender, to_prefixes=to, body=body,
        reply_to=reply_to, chat_id=chat_id,
    )  # fmt: skip


async def _inbox(cache: UnifiedCache, prefix: str) -> list[str]:
    return [m.body for m in await messaging.recv(cache, WakeRegistry(), recipient_prefix=prefix)]


async def test_the_same_ask_again_is_refused_and_names_the_first(cache: UnifiedCache) -> None:
    first = await _say(cache, "amy", ["zed"], "Can you review PR 12?")
    with pytest.raises(DuplicateAskError) as refused:
        await _say(cache, "amy", ["zed"], "Can you review PR 12?")
    assert refused.value.code == "duplicate_ask"
    assert refused.value.details() == {"post_id": first.post_id}
    assert str(refused.value) == (
        "duplicate_ask: you sent the same message to Reviewer under a minute ago; it was not "
        "sent again. Wait for the answer instead of repeating it."
    )
    assert await _inbox(cache, "zed") == ["Can you review PR 12?"]


async def test_case_and_spacing_do_not_make_a_new_ask(cache: UnifiedCache) -> None:
    await _say(cache, "amy", ["zed"], "Can you review PR 12?")
    with pytest.raises(DuplicateAskError):
        await _say(cache, "amy", ["zed"], "  can you   review PR 12? \n")


async def test_a_different_message_is_sent(cache: UnifiedCache) -> None:
    await _say(cache, "amy", ["zed"], "Can you review PR 12?")
    await _say(cache, "amy", ["zed"], "Can you review PR 13?")
    assert len(await _inbox(cache, "zed")) == 2


async def test_the_same_words_answering_another_message_are_sent(cache: UnifiedCache) -> None:
    one = await _say(cache, "zed", ["amy"], "first change")
    two = await _say(cache, "zed", ["amy"], "second change")
    await _say(cache, "amy", ["zed"], "Done.", reply_to=one.post_id)
    await _say(cache, "amy", ["zed"], "Done.", reply_to=two.post_id)
    assert await _inbox(cache, "zed") == ["Done.", "Done."]


async def test_the_same_ask_to_other_agents_is_sent(cache: UnifiedCache) -> None:
    group = await cache.agents.create_group_chat(
        "Team", ["amy", "zed", "bob"], mode="auto", now="2026-12-15T10:00Z"
    )
    await _say(cache, "amy", ["zed"], "Status?", chat_id=group.id)
    await _say(cache, "amy", ["zed", "bob"], "Status?", chat_id=group.id)
    assert await _inbox(cache, "bob") == ["Status?"]


async def test_the_same_ask_after_ten_minutes_is_sent(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now="2026-12-15T10:00Z")
    earlier = (
        datetime.now(UTC) - messaging.DUPLICATE_ASK_WINDOW - timedelta(minutes=1)
    ).isoformat()
    assert await cache.agents.insert_post(
        chat_id=chat.id, post_id="old1", message_ids=["old1"], to_prefixes=["zed"],
        from_prefix="amy", body="Status?", reply_to=None, mentions=None, held=None,
        notice=False, created_at=earlier, max_unacked=100,
    )  # fmt: skip
    await _say(cache, "amy", ["zed"], "Status?")
    assert await _inbox(cache, "zed") == ["Status?", "Status?"]


async def test_the_person_may_repeat_themselves(cache: UnifiedCache) -> None:
    await _say(cache, LOCAL, ["zed"], "Are you there?")
    await _say(cache, LOCAL, ["zed"], "Are you there?")
    assert await _inbox(cache, "zed") == ["Are you there?", "Are you there?"]
