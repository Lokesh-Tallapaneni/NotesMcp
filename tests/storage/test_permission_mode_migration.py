"""Migration 0069 lets an agent's permission mode be "ask" and keeps every agent's turns.

SQLite rebuilds ``managed_agents`` for the new CHECK, and dropping it cascades into the turns, so
the test writes an agent with a turn, its steps, its messages and its status, runs 0069 again as an
upgraded database would, and reads them all back.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotesMCPError
from tests.databases import make_cache

T0 = "2026-12-17T10:00:00+00:00"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "modes.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _rows(cache: UnifiedCache, sql: str) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in await cache._db.fetch_all(sql)]


async def _agent(cache: UnifiedCache, agent_id: str, mode: str) -> None:
    await cache._db.execute(
        "INSERT INTO managed_agents (id, name, runtime, workdir, permission_mode, key_prefix, "
        "settings, created_at, updated_at) VALUES (?, ?, 'claude', '/w', ?, ?, '{}', ?, ?)",
        (agent_id, agent_id.title(), mode, f"nmcp_{agent_id}", T0, T0),
    )


async def test_rerunning_0069_keeps_the_turns_steps_messages_and_status(
    cache: UnifiedCache,
) -> None:
    await _agent(cache, "planner", "edit")
    db = cache._db
    await db.execute(
        "INSERT INTO agent_turns (id, agent_id, message_id, peer, started_at, outcome) "
        "VALUES ('t1', 'planner', 'm1', '__local__', ?, 'done')",
        (T0,),
    )
    await db.execute("INSERT INTO agent_turn_steps (turn_id, steps) VALUES ('t1', '[]')")
    await db.execute("INSERT INTO agent_turn_messages (turn_id, message_id) VALUES ('t1', 'm1')")
    await db.execute(
        "INSERT INTO managed_agent_status (agent_id, state_since) VALUES ('planner', ?)", (T0,)
    )
    await db.execute("DELETE FROM _schema_version WHERE version >= 69")
    await cache.migrate()
    assert await _rows(cache, "SELECT id, permission_mode FROM managed_agents") == [
        ("planner", "edit")
    ]
    assert await _rows(cache, "SELECT id, agent_id, outcome FROM agent_turns") == [
        ("t1", "planner", "done")
    ]
    assert await _rows(cache, "SELECT turn_id FROM agent_turn_steps") == [("t1",)]
    assert await _rows(cache, "SELECT turn_id, message_id FROM agent_turn_messages") == [
        ("t1", "m1")
    ]
    assert await _rows(cache, "SELECT agent_id FROM managed_agent_status") == [("planner",)]
    # Deleting the agent still reaches its turns: the children point at the rebuilt table.
    await db.execute("DELETE FROM managed_agents WHERE id = 'planner'")
    assert await _rows(cache, "SELECT id FROM agent_turns") == []


async def test_ask_is_a_mode_and_a_made_up_one_is_not(cache: UnifiedCache) -> None:
    await _agent(cache, "asker", "ask")
    assert await _rows(cache, "SELECT permission_mode FROM managed_agents") == [("ask",)]
    with pytest.raises(NotesMCPError):
        await _agent(cache, "other", "sometimes")
