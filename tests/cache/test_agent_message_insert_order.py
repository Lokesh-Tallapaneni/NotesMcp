"""Every agent-message read orders and pages by insertion (``seq``), never by id: ULIDs minted by
two processes (stdio and --web) do not sort in the order the rows were written."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.agents.messaging import register
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

NOW = "2026-12-14T10:00:00+00:00"
# Written in this order; their ids sort the other way round.
WRITTEN = ["m9", "m5", "m1"]


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "agents.db"))
    await c.open()
    await c.migrate()
    for prefix in ("amy", "zed"):
        await register(c, prefix=prefix, display_name=prefix.title())
    yield c
    await c.close()


async def _direct(cache: UnifiedCache) -> None:
    for message_id in WRITTEN:
        assert await cache.agents.insert_agent_message(
            message_id=message_id, from_prefix="amy", to_prefix="zed", reply_to=None,
            body=message_id, created_at=NOW, max_unacked=100,
        )  # fmt: skip


async def _posts(cache: UnifiedCache, *, held: str | None = None) -> str:
    chat = await cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now=NOW)
    for message_id in WRITTEN:
        assert await cache.agents.insert_post(
            chat_id=chat.id, post_id=message_id, message_ids=[message_id], to_prefixes=["zed"],
            from_prefix="amy", body=message_id, reply_to=None, mentions=None, held=held,
            notice=False, created_at=NOW, max_unacked=100,
        )  # fmt: skip
    return chat.id


async def test_thread_history_is_newest_written_first_and_pages_by_it(
    cache: UnifiedCache,
) -> None:
    await _direct(cache)
    page = await cache.agents.list_thread_messages("zed", "amy", before_message_id=None, limit=2)
    assert [r["id"] for r in page] == ["m1", "m5"]
    rest = await cache.agents.list_thread_messages("zed", "amy", before_message_id="m5", limit=2)
    assert [r["id"] for r in rest] == ["m9"]


async def test_recent_messages_are_newest_written_first_and_page_by_it(
    cache: UnifiedCache,
) -> None:
    await _direct(cache)
    page = await cache.agents.list_recent_messages(before_message_id=None, limit=2)
    assert [r["id"] for r in page] == ["m1", "m5"]
    rest = await cache.agents.list_recent_messages(before_message_id="m5", limit=2)
    assert [r["id"] for r in rest] == ["m9"]


async def test_the_unread_inbox_is_read_in_written_order(cache: UnifiedCache) -> None:
    await _direct(cache)
    rows = await cache.agents.list_inbox_messages(
        recipient_prefix="zed", from_prefix=None, after_message_id=None, limit=2
    )
    assert [r["id"] for r in rows] == ["m9", "m5"]


async def test_chat_posts_are_in_written_order_and_page_by_it(cache: UnifiedCache) -> None:
    chat_id = await _posts(cache)
    page = await cache.agents.list_chat_posts(chat_id, before=None, limit=2)
    assert [p.post_id for p in page] == ["m5", "m1"]
    rest = await cache.agents.list_chat_posts(chat_id, before="m5", limit=2)
    assert [p.post_id for p in rest] == ["m9"]


async def test_held_messages_are_in_written_order(cache: UnifiedCache) -> None:
    await _posts(cache, held="approval")
    assert [r.id for r in await cache.agents.list_held(None)] == WRITTEN


async def test_each_senders_last_message_is_the_last_written(cache: UnifiedCache) -> None:
    chat_id = await _posts(cache)
    last_written = await cache.agents.get_chat_message("m1")
    assert last_written is not None
    assert await cache.agents.get_last_post_seqs(chat_id) == {"amy": last_written.seq}


async def test_chat_context_is_bounded_and_ordered_by_writing(cache: UnifiedCache) -> None:
    await register(cache, prefix="bob", display_name="Bob")
    chat = await cache.agents.create_group_chat("G", ["amy", "zed", "bob"], mode="auto", now=NOW)
    for message_id in [*WRITTEN, "m0"]:
        assert await cache.agents.insert_post(
            chat_id=chat.id, post_id=message_id, message_ids=[message_id], to_prefixes=["bob"],
            from_prefix="amy", body=message_id, reply_to=None, mentions=None, held=None,
            notice=False, created_at=NOW, max_unacked=100,
        )  # fmt: skip
    rows = await cache.agents.list_chat_context(chat.id, "zed", after="m9", before="m0", limit=10)
    assert [r.id for r in rows] == ["m5", "m1"]
