"""Managed agents, their turns and paused pairs, on a real cache."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ConflictError
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    try:
        yield c
    finally:
        await c.close()


async def _add(cache: UnifiedCache, name: str = "Planner") -> str:
    agent = await cache.agents.add_managed_agent(
        agent_id=f"ag-{name.lower()}",
        name=name,
        runtime="claude",
        workdir="/work",
        permission_mode="read-only",
        key_prefix=f"nmcp_{name.lower()}",
        settings={"model": None},
    )
    return agent.id


async def test_managed_agent_round_trip(cache: UnifiedCache) -> None:
    agent_id = await _add(cache)
    got = await cache.agents.get_managed_agent(agent_id)
    assert got is not None
    assert (got.name, got.runtime, got.state, got.enabled) == ("Planner", "claude", "stopped", True)
    assert got.settings == {"model": None}
    assert (await cache.agents.get_managed_agent_by_name("planner")) == got

    updated = await cache.agents.update_managed_agent(agent_id, state="idle", session_ref="s-1")
    assert updated is not None
    assert (updated.state, updated.session_ref) == ("idle", "s-1")
    assert [a.id for a in await cache.agents.list_managed_agents()] == [agent_id]

    assert await cache.agents.delete_managed_agent(agent_id) is True
    assert await cache.agents.get_managed_agent(agent_id) is None
    assert await cache.agents.delete_managed_agent(agent_id) is False


async def test_agent_name_is_unique_in_any_case(cache: UnifiedCache) -> None:
    await _add(cache, "Planner")
    with pytest.raises(ConflictError):
        await cache.agents.add_managed_agent(
            agent_id="ag-2",
            name="PLANNER",
            runtime="hermes",
            workdir="/w",
            permission_mode="read-only",
            key_prefix="nmcp_x",
            settings={},
        )


async def test_turns_page_newest_first_and_count_attempts(cache: UnifiedCache) -> None:
    agent_id = await _add(cache)
    ids = []
    for n in range(3):
        turn = await cache.agents.add_agent_turn(
            agent_id, message_id=f"m{n}", peer="nmcp_b", attempt=1
        )
        ids.append(turn.id)
    await cache.agents.update_agent_turn(ids[0], outcome="done", reply_message_id="r0")
    first = await cache.agents.list_agent_turns(agent_id, after=None, limit=2)
    assert [t.id for t in first] == [ids[2], ids[1]]
    rest = await cache.agents.list_agent_turns(agent_id, after=first[-1].id, limit=2)
    assert [t.id for t in rest] == [ids[0]]
    assert (rest[0].outcome, rest[0].reply_message_id) == ("done", "r0")
    assert rest[0].ended_at is not None
    assert {t.id for t in await cache.agents.list_working_agent_turns()} == {ids[1], ids[2]}
    await cache.agents.update_agent_turn(ids[1], outcome="failed", error="it stopped responding")
    await cache.agents.add_agent_turn(agent_id, message_id="m1", peer="nmcp_b", attempt=2)
    assert await cache.agents.list_agent_turn_errors(agent_id, "m1") == [
        "it stopped responding",
        None,
    ]


async def test_turn_links_its_messages_and_keeps_its_steps(cache: UnifiedCache) -> None:
    agent_id = await _add(cache)
    turn = await cache.agents.add_agent_turn(agent_id, message_id="m1", peer="nmcp_b", attempt=1)
    await cache.agents.link_turn_messages(turn.id, ["m1", "m3", "m2"])
    assert await cache.agents.list_turn_message_ids(turn.id) == ["m1", "m2", "m3"]
    assert await cache.agents.get_turn_steps(turn.id) == []
    steps = [{"id": "t1", "label": "Read a.py", "outcome": "done"}]
    await cache.agents.set_turn_steps(turn.id, steps)
    assert await cache.agents.get_turn_steps(turn.id) == steps


async def test_deleting_an_agent_deletes_its_turns(cache: UnifiedCache) -> None:
    agent_id = await _add(cache)
    await cache.agents.add_agent_turn(agent_id, message_id="m", peer="nmcp_b", attempt=1)
    await cache.agents.delete_managed_agent(agent_id)
    assert await cache.agents.list_working_agent_turns() == []


async def test_starting_a_turn_prunes_old_ended_turns(cache: UnifiedCache) -> None:
    agent_id = await _add(cache)
    old = await cache.agents.add_agent_turn(agent_id, message_id="m0", peer="nmcp_b", attempt=1)
    await cache.agents.update_agent_turn(old.id, outcome="done")
    still_working = await cache.agents.add_agent_turn(
        agent_id, message_id="m1", peer="nmcp_b", attempt=1
    )
    new = await cache.agents.add_agent_turn(
        agent_id, message_id="m2", peer="nmcp_b", attempt=1, prune_ended_before="9999-01-01"
    )
    kept = {t.id for t in await cache.agents.list_agent_turns(agent_id, after=None, limit=10)}
    assert kept == {still_working.id, new.id}
