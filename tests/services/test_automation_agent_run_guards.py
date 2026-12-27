"""Agent runs at their edges: two passes at once, what a run changes after its row is gone, agents
kept to some projects, long queues, and running a failed run again."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest

from notesmcp.agent_sessions.managed import STOPPED_BY_YOU
from notesmcp.agent_sessions.runtime import TurnError
from notesmcp.aggregator.archive_purge import purge_items
from notesmcp.core.errors import ConflictError
from notesmcp.core.ids import ItemId
from notesmcp.security.scope import Actor, PersonKeyRequiredError, acting_as
from notesmcp.services import (
    agent_chats,
    agent_conversations,
    agent_messaging,
    agent_sessions,
    automations,
    records,
)
from notesmcp.services import automation_agent_runs as runs
from notesmcp.services import automation_delivery as delivery
from notesmcp.services import automation_run_views as views
from tests.services.test_agent_sessions_service import Env, until
from tests.services.test_agent_sessions_service import env as _env
from tests.services.test_automation_agent_runs import (
    AGENT,
    _advance,
    _automation,
    _deals,
    _queue,
    _runs,
    _settled,
)

env = _env


@pytest.fixture
async def asked(env: Env) -> AsyncIterator[tuple[Env, Any]]:
    yield env, await env.create("Triage bot")


def _hold(env: Env) -> threading.Event:
    """Every turn goes on until the event is set."""
    gate = threading.Event()
    env.script.behaviour = lambda text, n: "ok" if gate.wait(10) else "late"
    return gate


def _bot(agent: Any) -> Actor:
    return Actor(prefix=agent.key_prefix, label=agent.name, scope="write", kind="agent")


async def _in_a_turn(env: Env) -> None:
    await _advance(env)
    await until(lambda: env.script.texts)


async def _events(env: Env, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    publish = env.agg.publish_event

    async def record(event: dict[str, Any]) -> None:
        if event["type"] == "agent_run":
            seen.append(event)
        await publish(event)

    monkeypatch.setattr(env.agg, "publish_event", record)
    return seen


async def test_run_pressed_on_two_runs_of_one_item_at_once_starts_one(asked: Any) -> None:
    env, agent = asked
    gate = _hold(env)
    await _automation(env, agent.id)
    await _automation(env, agent.id, name="Second")
    await _queue(env, "Bug")
    both = await _runs(env)
    await asyncio.gather(*(runs.approve_run(env.agg, env.wake, env.sup, r.id) for r in both))
    assert sorted(r.status for r in await _runs(env)) == ["queued", "working"]
    gate.set()


async def test_two_passes_at_once_keep_the_hourly_limit(asked: Any) -> None:
    env, agent = asked
    gate = _hold(env)
    await _automation(env, agent.id, agent={"start": "auto", "per_hour": 1})
    await _queue(env, "a", "b")
    assert sum(await asyncio.gather(_advance(env), _advance(env))) == 1
    gate.set()


@pytest.mark.parametrize("gone", ["item", "automation"])
async def test_a_run_whose_row_is_gone_still_starts_no_other(asked: Any, gone: str) -> None:
    env, agent = asked
    gate = _hold(env)
    first = await _automation(env, agent.id, agent={"start": "auto", "per_hour": 1})
    await _automation(env, agent.id, name="Second", events=["item.completed", "item.created"],
                      conditions={"expression": "'Made' in item.title"})  # fmt: skip
    (item,) = await _queue(env, "Bug")
    await _in_a_turn(env)
    if gone == "item":
        await env.agg.archive_item(ItemId(item))
        await purge_items(env.agg, [item])
        (run,) = await _runs(env)
        assert (run.status, run.title, run.item_id) == ("working", "(a deleted item)", None)
        assert (await views.run_page(env.agg, env.sup, run.id)).about == ""
    else:
        await automations.delete_automation(env.agg, first.id)
    with acting_as(_bot(agent)):
        await env.agg.add_item(title="Made by the run")
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert not any("Made" in r.title for r in await _runs(env))
    hour_ago = env.agg.clock() - timedelta(hours=1)
    assert await env.agg.cache.automation_agents.count_started_since(first.id, hour_ago) == 1
    gate.set()


async def test_what_an_agent_the_run_asked_changes_starts_no_run(asked: Any) -> None:
    env, agent = asked
    helper = await env.create("Helper", runtime="codex")
    gate = _hold(env)
    env.codex.behaviour = env.script.behaviour
    await _automation(env, agent.id, agent={"start": "auto"})
    await _queue(env, "Bug")
    await _in_a_turn(env)
    with acting_as(_bot(agent)):
        sent = await agent_messaging.send(
            env.agg, env.wake, from_prefix=agent.key_prefix, to_prefix=helper.key_prefix,
            body="File it", reply_to=None, chat_id=None, publish_event=None,
        )  # fmt: skip
    # A message between two agents waits for the person first.
    await agent_chats.approve(env.agg, env.wake, [sent.message.id])
    await until(lambda: env.codex.texts)
    with acting_as(_bot(helper)):
        await env.agg.add_item(title="Made by the helper")
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert len(await _runs(env)) == 1
    gate.set()


async def test_a_change_before_the_agent_read_the_prompt_is_its_own(asked: Any) -> None:
    env, agent = asked
    await _automation(env, agent.id)
    await _queue(env, "Bug")
    (run,) = await _runs(env)
    store = env.agg.cache.automation_agents
    await store.approve_agent_run(run.id)
    await store.begin_agent_run(run.id, at=env.agg.clock())
    # Posted, and no turn took it yet: the agent waits for a free slot.
    await store.set_agent_run_message(run.id, chat_id="c", message_id="m")
    with acting_as(_bot(agent)):
        await env.agg.add_item(title="Asked by hand")
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert any("Asked by hand" in r.title for r in await _runs(env))


async def test_an_agent_kept_to_a_project_is_not_told_of_another(asked: Any) -> None:
    env, _ = asked
    mine = str((await env.agg.create_project("Mine")).id)
    secret = str((await env.agg.create_project("Secret")).id)
    fenced = await env.create("Kept", projects=[mine])
    automation = await _automation(env, fenced.id)
    moved = await env.agg.add_item(title="Moves out", project_id=mine)
    await env.agg.add_item(title="Salary", body="123", project_id=secret)
    await env.agg.add_item(title="No project")
    await delivery.deliver_due(env.agg, env.agg.clock())
    (run,) = await _runs(env)
    assert run.title.endswith("Moves out")
    # The graph in the form counts what would really run.
    stored = await env.agg.cache.automations.get_automation(automation.id)
    assert stored is not None
    draft = automations.Draft(stored.events, stored.conditions, stored.message, None, stored.agent)
    assert (await automations.backtest(env.agg, draft, days=7)).matched == 1
    await env.agg.set_project(moved.id, secret)
    await runs.approve_run(env.agg, env.wake, env.sup, run.id)
    (failed,) = await _runs(env)
    assert failed.status_text == "Failed: Kept may not read the project this is in"
    assert env.script.texts == []


@pytest.mark.parametrize("how", ["off", "agent deleted"])
async def test_skipped_runs_of_a_deleted_record_say_nothing_of_it(asked: Any, how: str) -> None:
    env, agent = asked
    project = await _deals(env)
    automation = await _automation(env, agent.id, events=["record.created"],
                                   message="{{ record.title }}")  # fmt: skip
    done = await records.write_record(env.agg, project, "Deal", {"name": "Acme"}, author="t")
    await delivery.deliver_due(env.agg, env.agg.clock())
    await records.delete_record(env.agg, str(done.record["id"]))
    if how == "off":
        await automations.set_enabled(env.agg, automation.id, False)
    else:
        await agent_sessions.delete_agent(env.agg, env.sup, agent.id)
    (run,) = await _runs(env)
    page = await views.run_page(env.agg, env.sup, run.id)
    assert run.status == "skipped"
    assert "Acme" not in f"{page.prompt}{page.about}{page.run.title}"


async def test_a_long_queue_never_hides_another_automation(
    asked: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, agent = asked
    other = await env.create("Other")
    gate = _hold(env)
    monkeypatch.setattr(runs, "MAX_PER_HOUR", 1)
    long = {"start": "auto", "per_hour": 1}
    await _automation(env, agent.id, agent=long)
    await env.sup.stop_agent(agent.id)
    await _queue(env, "a", "b")
    await _automation(env, other.id, name="Second", agent=long)
    await _queue(env, "c")
    assert await _advance(env) == 1
    (started,) = [r for r in await _runs(env) if r.status == "working"]
    assert started.agent_name == "Other"
    gate.set()


async def test_a_run_you_stopped_part_way_says_so(asked: Any) -> None:
    env, agent = asked
    await _automation(env, agent.id, agent={"start": "auto"})
    await _queue(env, "Bug")
    await _advance(env)
    agents = env.agg.cache.agents

    async def answered() -> Any:
        turns = await agents.list_agent_turns(agent.id, after=None, limit=1)
        return turns[0] if turns and turns[0].outcome == "done" else None

    turn = await until(answered)
    # What a stop leaves when part of the answer was written.
    await agents.update_agent_turn(turn.id, outcome="done", error=STOPPED_BY_YOU)
    (run,) = await _settled(env)
    assert (run.status, run.status_text) == ("failed", "Stopped by you")


async def test_one_run_that_cannot_start_leaves_the_others(
    asked: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, agent = asked
    await _automation(env, agent.id, agent={"start": "auto"})
    await _automation(env, agent.id, name="Second", agent={"start": "auto"})
    start = agent_conversations.start_agent_conversation
    calls = 0

    async def broken_once(*args: Any, **kw: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("disk")
        return await start(*args, **kw)

    monkeypatch.setattr(agent_conversations, "start_agent_conversation", broken_once)
    await _queue(env, "a")
    assert await _advance(env) == 1
    (held,) = [r for r in await _runs(env) if r.status == "queued"]
    assert held.status_text == "It could not start and is tried again"
    assert {r.status for r in await _settled(env)} == {"done"}


async def test_run_again_tells_the_agent_the_same_and_is_a_run(asked: Any) -> None:
    env, agent = asked

    def fail(text: str, n: int) -> str:
        raise TurnError("failed", "the model refused")

    env.script.behaviour = fail
    await _automation(env, agent.id, agent={"start": "auto"})
    (item,) = await _queue(env, "Bug")
    (failed,) = await _settled(env)
    env.script.texts.clear()
    env.script.behaviour = lambda text, n: "ok"
    with acting_as(AGENT), pytest.raises(PersonKeyRequiredError):
        await runs.run_again(env.agg, env.wake, env.sup, failed.id)
    again = await runs.run_again(env.agg, env.wake, env.sup, failed.id)
    await _settled(env)
    now = {r.id: r for r in await _runs(env)}
    assert (now[again].status, now[again].item_id) == ("done", item)
    assert now[failed.id].status == "failed" and now[again].chat_id != failed.chat_id
    assert "It broke." in env.script.texts[0] and "Look at Bug" in env.script.texts[0]
    with pytest.raises(ConflictError, match="failed or was stopped"):
        await runs.run_again(env.agg, env.wake, env.sup, again)
    await env.agg.archive_item(ItemId(item))
    await purge_items(env.agg, [item])
    with pytest.raises(ConflictError, match="was deleted"):
        await runs.run_again(env.agg, env.wake, env.sup, failed.id)


async def test_runs_ended_together_are_told_to_open_pages(
    asked: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, agent = asked
    automation = await _automation(env, agent.id)
    await _queue(env, "a", "b")
    seen = await _events(env, monkeypatch)
    await automations.set_enabled(env.agg, automation.id, False)
    ended = {"type": "agent_run", "status": "skipped", "id": None}
    assert seen == [{**ended, "automation": automation.id}]


async def test_expiring_tells_open_pages_once(asked: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    env, agent = asked
    await _automation(env, agent.id)
    await _queue(env, "a", "b")
    seen = await _events(env, monkeypatch)
    later = env.agg.clock() + timedelta(hours=25)
    monkeypatch.setattr(env.agg, "_clock", lambda: later)
    await _advance(env)
    assert seen == [{"type": "agent_run", "status": "skipped", "id": None, "automation": None}]


async def test_the_overview_counts_runs_that_could_not_start(asked: Any) -> None:
    env, agent = asked
    automation = await _automation(env, agent.id, message="{{ item.due_text }}")
    await _queue(env, "Bug")
    found = await views.overview(env.agg, env.sup, automation.id)
    assert (found.ran, found.skipped, found.not_started) == (0, 0, 1)
