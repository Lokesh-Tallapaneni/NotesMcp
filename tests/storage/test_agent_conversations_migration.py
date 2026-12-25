"""Migrations 0071, 0072 and 0086 hand each agent's one session to one conversation.

Rows are written the way a pre-0071 server left them, then the migrations run again, as they
would on an upgraded database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

T0 = "2026-12-13T10:00:00+00:00"
T1 = "2026-12-13T10:05:00+00:00"
T2 = "2026-12-13T10:10:00+00:00"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "conversations.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _sql(cache: UnifiedCache, sql: str, params: tuple[Any, ...] = ()) -> None:
    await cache._db.execute(sql, params)


async def _sessions(cache: UnifiedCache) -> list[tuple[Any, ...]]:
    rows = await cache._db.fetch_all(
        "SELECT agent_id, chat_id, session_ref, fork FROM agent_chat_sessions ORDER BY agent_id"
    )
    return [tuple(r) for r in rows]


async def _agent(cache: UnifiedCache, agent_id: str, prefix: str, session: str | None) -> None:
    await _sql(
        cache,
        "INSERT INTO managed_agents (id, name, runtime, workdir, permission_mode, key_prefix,"
        " settings, session_ref, created_at, updated_at)"
        " VALUES (?, ?, 'claude', '/w', 'edit', ?, '{}', ?, ?, ?)",
        (agent_id, agent_id, prefix, session, T0, T0),
    )


async def _chat(
    cache: UnifiedCache, chat_id: str, kind: str, members: list[str], at: str,
    archived: str | None = None,
) -> None:  # fmt: skip
    await _sql(
        cache,
        "INSERT INTO agent_chats (id, kind, name, mode, created_at, last_activity_at, archived_at)"
        " VALUES (?, ?, NULL, 'approve', ?, ?, ?)",
        (chat_id, kind, T0, at, archived),
    )
    for prefix in members:
        member = "INSERT INTO agent_chat_members (chat_id, prefix) VALUES (?, ?)"
        await _sql(cache, member, (chat_id, prefix))


async def _rerun(cache: UnifiedCache) -> None:
    await _sql(cache, "DELETE FROM _schema_version WHERE version >= 71")
    await cache.migrate()


async def test_the_session_carries_on_in_the_direct_chat(cache: UnifiedCache) -> None:
    await _agent(cache, "a1", "nmcp_a", "sess-a")
    await _chat(cache, "direct:nmcp_a", "direct", ["nmcp_a"], T0)
    await _chat(cache, "group:g1", "group", ["nmcp_a", "nmcp_b"], T2)
    await _rerun(cache)
    assert await _sessions(cache) == [("a1", "direct:nmcp_a", "sess-a", 0)]


async def test_without_a_direct_chat_the_latest_open_group_chat_keeps_it(
    cache: UnifiedCache,
) -> None:
    await _agent(cache, "a1", "nmcp_a", "sess-a")
    await _chat(cache, "group:old", "group", ["nmcp_a"], T0)
    await _chat(cache, "group:new", "group", ["nmcp_a"], T1)
    await _chat(cache, "group:gone", "group", ["nmcp_a"], T2, archived=T2)
    await _rerun(cache)
    assert await _sessions(cache) == [("a1", "group:new", "sess-a", 0)]


async def test_an_agent_without_a_session_or_a_chat_gets_none(cache: UnifiedCache) -> None:
    await _agent(cache, "a1", "nmcp_a", None)
    await _agent(cache, "a2", "nmcp_b", "sess-b")
    await _chat(cache, "group:g1", "group", ["nmcp_a"], T0)
    await _rerun(cache)
    assert await _sessions(cache) == []


async def test_rerunning_changes_nothing(cache: UnifiedCache) -> None:
    await _agent(cache, "a1", "nmcp_a", "sess-a")
    await _chat(cache, "group:g1", "group", ["nmcp_a"], T0)
    await _rerun(cache)
    await _rerun(cache)
    assert await _sessions(cache) == [("a1", "group:g1", "sess-a", 0)]


async def test_an_agent_with_only_a_chat_with_another_agent_keeps_its_session_there(
    cache: UnifiedCache,
) -> None:
    await _agent(cache, "a1", "nmcp_a", "sess-a")
    await _chat(cache, "pair:nmcp_a|nmcp_b", "pair", ["nmcp_a", "nmcp_b"], T1)
    await _rerun(cache)
    assert await _sessions(cache) == [("a1", "pair:nmcp_a|nmcp_b", "sess-a", 0)]
