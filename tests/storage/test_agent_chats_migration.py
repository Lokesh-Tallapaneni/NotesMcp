"""Migration 0054 puts every agent message into a chat and links every turn to its message.

Rows are written the way a pre-0054 server wrote them (no chat side rows), then 0054 runs again,
as it would on an upgraded database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache import pair_chat_id
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotesMCPError
from tests.databases import make_cache

T0 = "2026-12-13T10:00:00+00:00"
T1 = "2026-12-13T10:05:00+00:00"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "chats.db"))
    await c.open()
    await c.migrate()
    await c.insert_api_key(
        prefix="phone1",
        secret_sha256=b"x" * 32,
        label="phone",
        created_at=T0,
        scope="admin",
        expires_at=None,
        kind="person",
    )
    yield c
    await c.close()


async def _sql(cache: UnifiedCache, sql: str, params: tuple[Any, ...] = ()) -> None:
    await cache._db.execute(sql, params)


Row = tuple[Any, ...]


async def _rows(cache: UnifiedCache, sql: str, params: Row = ()) -> list[Row]:
    return [tuple(r) for r in await cache._db.fetch_all(sql, params)]


async def _message(cache: UnifiedCache, mid: str, frm: str, to: str, at: str = T0) -> None:
    await _sql(
        cache,
        "INSERT INTO agent_messages (id, from_prefix, to_prefix, reply_to, body, created_at) "
        "VALUES (?, ?, ?, NULL, 'hi', ?)",
        (mid, frm, to, at),
    )


async def _rerun_0054(cache: UnifiedCache) -> None:
    await _sql(cache, "DELETE FROM _schema_version WHERE version >= 54")
    await cache.migrate()


async def test_backfill_puts_person_rows_in_the_direct_chat(cache: UnifiedCache) -> None:
    await _message(cache, "m1", "__local__", "agentA")
    await _message(cache, "m2", "agentA", "phone1", T1)
    await _rerun_0054(cache)
    assert await _rows(
        cache, "SELECT message_id, chat_id, post_id FROM agent_message_chat ORDER BY message_id"
    ) == [("m1", "direct:agentA", "m1"), ("m2", "direct:agentA", "m2")]
    assert await _rows(
        cache, "SELECT id, kind, mode, created_at, last_activity_at FROM agent_chats"
    ) == [("direct:agentA", "direct", "auto", T0, T1)]
    assert await _rows(cache, "SELECT chat_id, prefix FROM agent_chat_members") == [
        ("direct:agentA", "agentA")
    ]


async def test_backfill_puts_agent_rows_in_a_pair_chat_in_approve_mode(cache: UnifiedCache) -> None:
    await _message(cache, "m1", "zed", "amy")
    await _message(cache, "m2", "amy", "zed", T1)
    await _rerun_0054(cache)
    assert await _rows(cache, "SELECT id, kind, mode FROM agent_chats") == [
        ("pair:amy:zed", "pair", "approve")
    ]
    assert await _rows(
        cache,
        "SELECT prefix FROM agent_chat_members WHERE chat_id = 'pair:amy:zed' ORDER BY prefix",
    ) == [("amy",), ("zed",)]
    assert await _rows(cache, "SELECT DISTINCT chat_id FROM agent_message_chat") == [
        ("pair:amy:zed",)
    ]


async def test_backfill_names_a_pair_the_way_new_messages_do(cache: UnifiedCache) -> None:
    # Key prefixes mix cases; the pair id orders them by code point, as pair_chat_id does.
    await _message(cache, "m1", "nmcp_abc", "nmcp_Zed")
    await _rerun_0054(cache)
    assert await _rows(cache, "SELECT id FROM agent_chats") == [
        (pair_chat_id("nmcp_abc", "nmcp_Zed"),)
    ]


async def test_backfill_skips_messages_between_people(cache: UnifiedCache) -> None:
    await _message(cache, "m1", "__local__", "phone1")
    await _rerun_0054(cache)
    assert await _rows(cache, "SELECT * FROM agent_message_chat") == []
    assert await _rows(cache, "SELECT * FROM agent_chats") == []


async def test_backfill_links_every_turn_to_its_message(cache: UnifiedCache) -> None:
    await _message(cache, "m1", "__local__", "agentA")
    await _sql(
        cache,
        "INSERT INTO managed_agents (id, name, runtime, workdir, permission_mode, key_prefix, "
        "settings, created_at, updated_at) VALUES ('ag1', 'A', 'claude', '.', 'read-only', "
        "'agentA', '{}', ?, ?)",
        (T0, T0),
    )
    await _sql(
        cache,
        "INSERT INTO agent_turns (id, agent_id, message_id, peer, started_at) "
        "VALUES ('t1', 'ag1', 'm1', '__local__', ?)",
        (T0,),
    )
    await _rerun_0054(cache)
    assert await _rows(cache, "SELECT turn_id, message_id FROM agent_turn_messages") == [
        ("t1", "m1")
    ]


async def test_rerunning_the_backfill_changes_nothing(cache: UnifiedCache) -> None:
    await _message(cache, "m1", "__local__", "agentA")
    await _rerun_0054(cache)
    await _rerun_0054(cache)
    assert await _rows(cache, "SELECT COUNT(*) FROM agent_message_chat") == [(1,)]
    assert await _rows(cache, "SELECT COUNT(*) FROM agent_chats") == [(1,)]


async def test_held_rejects_unknown_values(cache: UnifiedCache) -> None:
    await _message(cache, "m1", "__local__", "agentA")
    await _rerun_0054(cache)
    with pytest.raises(NotesMCPError):
        await _sql(cache, "UPDATE agent_message_chat SET held = 'maybe' WHERE message_id = 'm1'")


async def test_0055_moves_a_pair_pause_into_its_pair_chat(cache: UnifiedCache) -> None:
    chat = await cache.agents.ensure_pair_chat("nmcp_b", "nmcp_a", mode="auto", now=T0)
    await _sql(
        cache,
        "CREATE TABLE IF NOT EXISTS agent_pair_state "
        "(pair TEXT PRIMARY KEY, replies INTEGER NOT NULL DEFAULT 0, paused_at TEXT)",
    )
    await _sql(cache, "INSERT INTO agent_pair_state VALUES ('nmcp_a|nmcp_b', 7, ?)", (T1,))
    await _sql(cache, "DELETE FROM _schema_version WHERE version >= 55")
    await cache.migrate()
    moved = await cache.agents.get_chat(chat.id)
    assert (moved.reply_count, moved.paused_at) == (7, T1)
