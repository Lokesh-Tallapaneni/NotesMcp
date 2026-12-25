"""Chats over the agent inbox: creating them, writing a post to several agents, queue removal."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from notesmcp.agents.messaging import register
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.ulid import new_ulid
from tests.databases import make_cache

NOW = "2026-12-13T10:00:00+00:00"
OLD = "2000-01-01T00:00:00+00:00"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "chats.db"))
    await c.open()
    await c.migrate()
    for prefix in ("amy", "zed", "bob"):
        await register(c, prefix=prefix, display_name=prefix.title())
    yield c
    await c.close()


async def _post(cache: UnifiedCache, chat_id: str, to: list[str], **kw: object) -> list[str]:
    ids = [new_ulid() for _ in to]
    fields: dict[str, object] = {
        "from_prefix": "__local__", "body": "hello", "reply_to": None, "mentions": None,
        "held": None, "notice": False, "created_at": NOW,
    }  # fmt: skip
    fields.update(kw)
    ok = await cache.agents.insert_post(
        chat_id=chat_id,
        post_id=ids[0],
        message_ids=ids,
        to_prefixes=to,
        max_unacked=100,
        **fields,  # type: ignore[arg-type]
    )
    assert ok
    return ids


async def test_ensure_pair_chat_is_idempotent_and_order_free(cache: UnifiedCache) -> None:
    one = await cache.agents.ensure_pair_chat("zed", "amy", mode="approve", now=NOW)
    two = await cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now=NOW)
    assert one.id == two.id == "pair:amy:zed"
    assert two.mode == "approve"
    assert (one.kind, one.mode) == ("pair", "approve")
    assert [m.prefix for m in await cache.agents.list_chat_members(one.id)] == ["amy", "zed"]


async def test_ensure_direct_chat_is_auto(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_direct_chat("amy", now=NOW)
    assert (chat.id, chat.kind, chat.mode) == ("direct:amy", "direct", "auto")


async def test_group_chat_keeps_name_members_and_mode(cache: UnifiedCache) -> None:
    chat = await cache.agents.create_group_chat("Review", ["amy", "zed"], mode="auto", now=NOW)
    assert chat.id.startswith("group:")
    assert (chat.name, chat.mode) == ("Review", "auto")
    await cache.agents.set_chat_members(chat.id, ["amy", "bob"])
    assert [m.prefix for m in await cache.agents.list_chat_members(chat.id)] == ["amy", "bob"]


async def test_insert_post_writes_one_row_per_recipient_with_one_post_id(
    cache: UnifiedCache,
) -> None:
    chat = await cache.agents.create_group_chat("Review", ["amy", "zed"], mode="auto", now=NOW)
    ids = await _post(cache, chat.id, ["amy", "zed"], mentions="all")
    posts = await cache.agents.list_chat_posts(chat.id, before=None, limit=10)
    assert len(posts) == 1
    assert posts[0].post_id == ids[0]
    assert posts[0].mentions == "all"
    assert sorted(m.to_prefix for m in posts[0].messages) == ["amy", "zed"]


async def test_insert_post_over_the_cap_writes_nothing(cache: UnifiedCache) -> None:
    chat = await cache.agents.create_group_chat("Review", ["amy", "zed"], mode="auto", now=NOW)
    ok = await cache.agents.insert_post(
        chat_id=chat.id, post_id="p1", message_ids=["p1", "p2"], to_prefixes=["amy", "zed"],
        from_prefix="__local__", body="x", reply_to=None, mentions=None, held=None,
        notice=False, created_at=NOW, max_unacked=0,
    )  # fmt: skip
    assert ok is False
    assert await cache.agents.list_chat_posts(chat.id, before=None, limit=10) == []


async def test_posts_page_newest_last(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_direct_chat("amy", now=NOW)
    first = await cache.agents.insert_post(
        chat_id=chat.id, post_id="a1", message_ids=["a1"], to_prefixes=["amy"],
        from_prefix="__local__", body="one", reply_to=None, mentions=None, held=None,
        notice=False, created_at=NOW, max_unacked=100,
    )  # fmt: skip
    second = await cache.agents.insert_post(
        chat_id=chat.id, post_id="a2", message_ids=["a2"], to_prefixes=["amy"],
        from_prefix="__local__", body="two", reply_to=None, mentions=None, held=None,
        notice=False, created_at=NOW, max_unacked=100,
    )  # fmt: skip
    assert first and second
    assert [
        p.post_id for p in await cache.agents.list_chat_posts(chat.id, before=None, limit=10)
    ] == [
        "a1",
        "a2",
    ]
    assert [
        p.post_id for p in await cache.agents.list_chat_posts(chat.id, before="a2", limit=10)
    ] == ["a1"]


async def test_set_held_releases_and_edits(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_pair_chat("amy", "zed", mode="approve", now=NOW)
    [mid] = await _post(cache, chat.id, ["zed"], from_prefix="amy", held="approval")
    assert [m.id for m in await cache.agents.list_held(chat.id)] == [mid]
    assert await cache.agents.count_held() == 1
    await cache.agents.set_held([mid], None, body="edited", edited_by="person")
    assert await cache.agents.count_held() == 0
    [post] = await cache.agents.list_chat_posts(chat.id, before=None, limit=10)
    assert (post.body, post.edited_by, post.held) == ("edited", "person", None)


async def test_delete_unread_message_refuses_a_read_row(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_direct_chat("amy", now=NOW)
    [unread] = await _post(cache, chat.id, ["amy"])
    assert await cache.agents.delete_unread_message(unread) is True
    [read] = await _post(cache, chat.id, ["amy"], body="again")
    await cache.agents.mark_agent_message_acked(read, to_prefix="amy", at=NOW)
    assert await cache.agents.delete_unread_message(read) is False


async def test_mark_member_seen_moves_the_cursor(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_pair_chat("amy", "zed", mode="approve", now=NOW)
    await cache.agents.mark_member_seen(chat.id, "amy", "m9")
    seen = {m.prefix: m.last_seen_message_id for m in await cache.agents.list_chat_members(chat.id)}
    assert seen == {"amy": "m9", "zed": None}


async def test_chat_reply_count_and_paused_chats(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now=NOW)
    assert [await cache.agents.count_chat_reply(chat.id) for _ in range(2)] == [1, 2]
    assert await cache.agents.list_paused_chats() == []
    await cache.agents.update_chat(chat.id, paused_at=NOW)
    assert [c.id for c in await cache.agents.list_paused_chats()] == [chat.id]


async def test_unread_chat_rows_skip_held_and_keep_order(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_pair_chat("amy", "zed", mode="approve", now=NOW)
    first = await _post(cache, chat.id, ["amy"], from_prefix="zed", body="first")
    await _post(cache, chat.id, ["amy"], from_prefix="zed", body="held", held="approval")
    last = await _post(cache, chat.id, ["amy"], from_prefix="zed", body="last", notice=True)
    rows = await cache.agents.list_unread_chat_rows("amy", limit=10)
    assert [(r.id, r.body, r.notice) for r in rows] == [
        (first[0], "first", False), (last[0], "last", True),
    ]  # fmt: skip


async def test_unread_chat_rows_leave_out_paused_chats(cache: UnifiedCache) -> None:
    paused = await cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now=NOW)
    open_chat = await cache.agents.ensure_pair_chat("amy", "bob", mode="auto", now=NOW)
    await _post(cache, paused.id, ["amy"], from_prefix="zed", body="waits")
    kept = await _post(cache, open_chat.id, ["amy"], from_prefix="bob", body="now")
    await cache.agents.update_chat(paused.id, paused_at=NOW)
    rows = await cache.agents.list_unread_chat_rows("amy", limit=1)
    assert [r.id for r in rows] == kept


async def test_chat_context_reads_others_posts_between_two_rows(cache: UnifiedCache) -> None:
    chat = await cache.agents.create_group_chat("G", ["amy", "zed", "bob"], mode="approve", now=NOW)
    sent = [("zed", "bob", None), ("bob", "zed", None), ("amy", "zed", None),
            ("zed", "bob", "approval"), ("zed", "bob", "declined"), ("bob", "zed", None),
            ("zed", "amy", None)]  # fmt: skip
    ids = [
        (await _post(cache, chat.id, [to], from_prefix=sender, body=f"b{n}", held=held))[0]
        for n, (sender, to, held) in enumerate(sent)
    ]
    rows = await cache.agents.list_chat_context(
        chat.id, "amy", after=ids[0], before=ids[6], limit=10
    )
    assert [(r.from_prefix, r.body) for r in rows] == [("bob", "b1"), ("bob", "b5")]
    newest = await cache.agents.list_chat_context(
        chat.id, "amy", after=None, before=ids[6], limit=1
    )
    assert [r.body for r in newest] == ["b5"]


async def _prune(cache: UnifiedCache, message_id: str) -> None:
    """Delete one message row, as retention does (its order and chat rows go with it)."""
    async with cache.transaction():
        await cache._db.execute("DELETE FROM agent_messages WHERE id = ?", (message_id,))


async def test_a_post_whose_first_row_was_pruned_still_pages_back(cache: UnifiedCache) -> None:
    # Retention removed the first recipient's read row; the second recipient's row remains.
    chat = await cache.agents.create_group_chat("Review", ["amy", "zed"], mode="auto", now=NOW)
    older = await _post(cache, chat.id, ["amy"])
    post = await _post(cache, chat.id, ["amy", "zed"])
    await _prune(cache, post[0])
    page = await cache.agents.list_chat_posts(chat.id, before=post[0], limit=10)
    assert [p.post_id for p in page] == [older[0]]


async def test_a_message_after_a_pruned_one_is_unread_past_the_read_mark(
    cache: UnifiedCache,
) -> None:
    chat = await cache.agents.ensure_direct_chat("amy", now=NOW)
    [read] = await _post(cache, chat.id, ["__local__"], from_prefix="amy")
    await cache.agents.mark_chat_seen(chat.id)
    await _prune(cache, read)
    await _post(cache, chat.id, ["__local__"], from_prefix="amy", body="a new answer")
    newest = (await cache.agents.get_newest_unread_by_chat("__local__"))[chat.id]
    assert newest.body == "a new answer"


async def test_the_newest_unread_per_chat_is_picked_in_sql(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Agents list read every unread message (bodies, five joins) and kept the last per
    chat in Python; a person who seldom opens chats paid the most (S5-02)."""
    chats = [
        await cache.agents.ensure_direct_chat("amy", now=NOW),
        await cache.agents.ensure_direct_chat("zed", now=NOW),
    ]
    for chat, sender in zip(chats, ("amy", "zed"), strict=True):
        for n in range(5):
            await _post(cache, chat.id, ["__local__"], from_prefix=sender, body=f"{sender} {n}")
    rows_read = 0
    real = cache._db.query

    @contextlib.asynccontextmanager
    async def counting(sql: str, params: Any = ()) -> Any:
        nonlocal rows_read
        async with real(sql, params) as cur:

            async def rows() -> Any:
                nonlocal rows_read
                async for row in cur:
                    rows_read += 1
                    yield row

            yield rows()

    monkeypatch.setattr(cache._db, "query", counting)
    newest = await cache.agents.get_newest_unread_by_chat("__local__")
    assert {chat: row.body for chat, row in newest.items()} == {
        chats[0].id: "amy 4",
        chats[1].id: "zed 4",
    }
    assert rows_read == 2


@pytest.mark.sqlite_only(reason="reads SQLite's query plan")
async def test_post_and_reply_lookups_use_an_index(cache: UnifiedCache) -> None:
    conn = cache._require_conn()
    for sql in (
        "SELECT * FROM agent_message_chat WHERE post_id = 'p'",
        "SELECT * FROM agent_turns WHERE reply_message_id = 'm'",
    ):
        async with conn.execute("EXPLAIN QUERY PLAN " + sql) as cur:
            plan = " ".join(str(row[3]) for row in await cur.fetchall())
        assert "USING INDEX" in plan, (sql, plan)


async def test_unread_chat_rows_leave_out_skipped_chats_before_the_limit(
    cache: UnifiedCache,
) -> None:
    busy = await cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now=NOW)
    free = await cache.agents.ensure_pair_chat("amy", "bob", mode="auto", now=NOW)
    await _post(cache, busy.id, ["amy"], from_prefix="zed", body="first")
    await _post(cache, busy.id, ["amy"], from_prefix="zed", body="second")
    kept = await _post(cache, free.id, ["amy"], from_prefix="bob", body="now")
    # A chat already answering could otherwise fill the page and hide every other chat.
    rows = await cache.agents.list_unread_chat_rows("amy", limit=1, skip=[busy.id])
    assert [r.id for r in rows] == kept


async def test_the_turn_at_a_moment_is_looked_up_within_its_chat(cache: UnifiedCache) -> None:
    agent = await cache.agents.add_managed_agent(
        agent_id="ag-amy", name="Amy", runtime="claude", workdir="/work",
        permission_mode="read-only", key_prefix="amy", settings={},
    )  # fmt: skip
    one = await cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now=NOW)
    two = await cache.agents.ensure_pair_chat("amy", "bob", mode="auto", now=NOW)
    [first] = await _post(cache, one.id, ["amy"], from_prefix="zed")
    [second] = await _post(cache, two.id, ["amy"], from_prefix="bob")
    turn = await cache.agents.add_agent_turn(agent.id, message_id=first, peer="zed", attempt=1)
    # A later turn in another chat overlaps it: answers run in each chat at once.
    await cache.agents.add_agent_turn(agent.id, message_id=second, peer="bob", attempt=1)
    moment = datetime.now(UTC).isoformat()
    found = await cache.agents.find_agent_turn_at(agent.id, moment, chat_id=one.id)
    assert found is not None and found.id == turn.id
