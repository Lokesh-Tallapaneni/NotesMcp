"""Agent runs at their edges: two passes at once, what a run changes after its row is gone, agents
kept to some projects, long queues, and running a failed run again."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

import pytest

from notesmcp.agent_sessions.managed import STOPPED_BY_YOU
from notesmcp.agent_sessions.runtime import TurnError
from notesmcp.agents.chat_routing import LOOPBACK_PREFIX
from notesmcp.aggregator.archive_purge import purge_items
from notesmcp.core.errors import ConflictError, DatabaseBusyError
from notesmcp.core.ids import ItemId
from notesmcp.security import api_keys
from notesmcp.security.api_key_middleware import keyless_mcp_actor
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


async def test_what_a_self_run_agent_does_for_a_run_starts_no_run(asked: Any) -> None:
    env, agent = asked
    minted = await api_keys.mint(env.agg.cache, label="Reviewer")
    reviewer = Actor(prefix=minted.prefix, label="Reviewer", scope="write", kind="agent")
    await agent_messaging.register(
        env.agg, prefix=reviewer.prefix, display_name="Reviewer", about=None
    )
    gate = _hold(env)
    await _automation(env, agent.id, agent={"start": "auto"})
    await _queue(env, "Bug")
    await _in_a_turn(env)
    with acting_as(_bot(agent)):
        sent = await agent_messaging.send(
            env.agg, env.wake, from_prefix=agent.key_prefix, to_prefix=reviewer.prefix,
            body="File it", reply_to=None, chat_id=None, publish_event=None,
        )  # fmt: skip
    # Not sent yet: what it does meanwhile is its own.
    with acting_as(reviewer):
        await env.agg.add_item(title="Own work")
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert len(await _runs(env)) == 2
    await agent_chats.approve(env.agg, env.wake, [sent.message.id])
    with acting_as(reviewer):
        await env.agg.add_item(title="Made for the run")
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert not any("Made for" in r.title for r in await _runs(env))
    # It says "On it" first and does the work after.
    with acting_as(reviewer):
        await agent_messaging.send(
            env.agg, env.wake, from_prefix=reviewer.prefix, to_prefix=agent.key_prefix,
            body="On it", reply_to=sent.message.id, chat_id=None, publish_event=None,
        )  # fmt: skip
        await env.agg.add_item(title="Made for it after the answer")
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert not any("Made for" in r.title for r in await _runs(env))
    gate.set()


async def _asked_outside(env: Env, agent: Any, prefix: str) -> str:
    """The run's agent, at work on its run, asks ``prefix``; the message's id."""
    await agent_messaging.register(env.agg, prefix=prefix, display_name="Reviewer", about=None)
    await _automation(env, agent.id, agent={"start": "auto"})
    await _queue(env, "Bug")
    await _in_a_turn(env)
    with acting_as(_bot(agent)):
        sent = await agent_messaging.send(
            env.agg, env.wake, from_prefix=agent.key_prefix, to_prefix=prefix,
            body="File it", reply_to=None, chat_id=None, publish_event=None,
        )  # fmt: skip
    await agent_chats.approve(env.agg, env.wake, [sent.message.id])
    return sent.message.id


@pytest.mark.parametrize(
    ("read", "answered", "hours"), [(False, False, 24), (True, False, 24), (True, True, 1)]
)
async def test_a_message_to_a_self_run_agent_does_not_hide_its_work_for_good(
    asked: Any, read: bool, answered: bool, hours: int
) -> None:
    env, agent = asked
    reviewer = (await api_keys.mint(env.agg.cache, label="Reviewer")).prefix
    gate = _hold(env)
    sent = await _asked_outside(env, agent, reviewer)
    if read:
        await agent_messaging.ack(env.agg, prefix=reviewer, message_ids=[sent])
    if answered:
        await agent_messaging.send(
            env.agg, env.wake, from_prefix=reviewer, to_prefix=agent.key_prefix,
            body="Done", reply_to=sent, chat_id=None, publish_event=None,
        )  # fmt: skip
    # However far back the changes looked at go, as in the form's graph.
    long_ago = (env.agg.clock() - timedelta(days=7)).isoformat()
    windows = await env.agg.cache.automation_agents.list_run_windows(long_ago)
    (own,) = [w for w in windows if w.prefix == reviewer]
    assert own.ended_at is not None and own.label == "Reviewer"
    lasts = datetime.fromisoformat(own.ended_at) - datetime.fromisoformat(own.started_at)
    assert timedelta(hours=hours) <= lasts < timedelta(hours=hours, minutes=5)
    gate.set()


async def test_a_message_read_days_later_still_counts(asked: Any) -> None:
    env, agent = asked
    reviewer = (await api_keys.mint(env.agg.cache, label="Reviewer")).prefix
    gate = _hold(env)
    sent = await _asked_outside(env, agent, reviewer)
    gate.set()
    await _settled(env)
    monday = env.agg.clock() + timedelta(days=3)
    await env.agg.cache.agents.mark_agent_messages_delivered([sent], at=monday.isoformat())
    windows = await env.agg.cache.automation_agents.list_run_windows(monday.isoformat())
    assert [w.prefix for w in windows] == [reviewer]


async def test_a_session_without_a_key_asked_by_a_run_starts_no_run(asked: Any) -> None:
    env, agent = asked
    keyless = keyless_mcp_actor("session")
    gate = _hold(env)
    await _asked_outside(env, agent, keyless.prefix)
    with acting_as(keyless):
        await env.agg.add_item(title="Made for the run")
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert len(await _runs(env)) == 1
    windows = await env.agg.cache.automation_agents.list_run_windows(env.agg.clock().isoformat())
    assert keyless.label in {w.label for w in windows}
    gate.set()


async def test_the_person_a_run_writes_to_is_no_agent_of_it(asked: Any) -> None:
    env, agent = asked
    await _automation(env, agent.id, agent={"start": "auto"})
    await _queue(env, "Bug")
    await _settled(env)
    windows = await env.agg.cache.automation_agents.list_run_windows(
        (env.agg.clock() - timedelta(hours=1)).isoformat()
    )
    assert {w.prefix for w in windows} == {agent.key_prefix}


async def test_an_item_moved_while_its_prompt_waits_never_reaches_the_agent(asked: Any) -> None:
    env, _ = asked
    mine = str((await env.agg.create_project("Mine")).id)
    secret = str((await env.agg.create_project("Secret")).id)
    fenced = await env.create("Kept", projects=[mine])
    await _automation(env, fenced.id)
    moved = await env.agg.add_item(title="Moves out", project_id=mine)
    await delivery.deliver_due(env.agg, env.agg.clock())
    (run,) = await _runs(env)
    await env.agg.cache.automation_agents.approve_agent_run(run.id)
    # Its prompt is posted while the agent is stopped, so nothing reads it yet.
    await agent_sessions.stop_agent(env.agg, env.sup, fenced.id)
    await env.agg.cache.automation_agents.begin_agent_run(run.id, at=env.agg.clock())
    chat = await agent_conversations.start_agent_conversation(
        env.agg, fenced.id, title="t", publish_event=None
    )
    posted = await agent_chats.post_from_owner(
        env.agg, env.wake, owner_prefix=LOOPBACK_PREFIX, chat_id=chat.chat.id,
        body="Look at Moves out", reply_to=None, publish_event=None,
    )  # fmt: skip
    await env.agg.cache.automation_agents.set_agent_run_message(
        run.id, chat_id=chat.chat.id, message_id=posted.messages[0].id
    )
    await env.agg.set_project(moved.id, secret)
    await agent_sessions.start_agent(env.agg, env.sup, fenced.id)
    (failed,) = await _settled(env)
    assert failed.status_text == "Failed: Kept may not read the project this is in"
    assert env.script.texts == []


async def test_deleted_records_reach_a_kept_agent_and_do_not_block_each_other(asked: Any) -> None:
    env, _ = asked
    project = await _deals(env)
    fenced = await env.create("Kept", projects=[project])
    await _automation(env, fenced.id, events=["record.deleted"],
                      message="Gone", agent={"start": "auto"})  # fmt: skip
    for name in ("Acme", "Bolt"):
        done = await records.write_record(env.agg, project, "Deal", {"name": name}, author="t")
        await records.delete_record(env.agg, str(done.record["id"]))
    await delivery.deliver_due(env.agg, env.agg.clock())
    assert await _advance(env) == 2
    assert {r.status for r in await _settled(env)} == {"done"}
    assert not any("type:" in text for text in env.script.texts)


async def test_a_busy_database_leaves_the_run_queued(
    asked: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, agent = asked
    await _automation(env, agent.id, agent={"start": "auto"})
    start = agent_conversations.start_agent_conversation

    async def busy(*args: Any, **kw: Any) -> Any:
        raise DatabaseBusyError("locked")

    monkeypatch.setattr(agent_conversations, "start_agent_conversation", busy)
    await _queue(env, "Bug")
    assert await _advance(env) == 0
    assert [r.status for r in await _runs(env)] == ["queued"]
    monkeypatch.setattr(agent_conversations, "start_agent_conversation", start)
    assert {r.status for r in await _settled(env)} == {"done"}


async def test_run_again_right_after_a_stop_and_only_once(asked: Any) -> None:
    env, agent = asked
    await _automation(env, agent.id, agent={"start": "auto"})
    await _queue(env, "Bug")
    await _in_a_turn(env)
    agents = env.agg.cache.agents
    (turn,) = await agents.list_agent_turns(agent.id, after=None, limit=1)
    (run,) = await _runs(env)

    async def answered() -> bool:
        (now,) = await agents.list_agent_turns(agent.id, after=None, limit=1)
        return now.outcome == "done"

    await until(answered)
    await agents.update_agent_turn(turn.id, outcome="done", error=STOPPED_BY_YOU)
    gate = _hold(env)
    # No pass has seen the stop yet.
    again = await runs.run_again(env.agg, env.wake, env.sup, run.id)
    with pytest.raises(ConflictError, match="already runs again"):
        await runs.run_again(env.agg, env.wake, env.sup, run.id)
    assert {r.id for r in await _runs(env)} == {run.id, again}
    gate.set()


async def test_an_agent_that_gave_up_gets_no_more_runs(asked: Any) -> None:
    env, agent = asked
    await _automation(env, agent.id, agent={"start": "auto"})
    # What giving up after repeated crashes leaves: switched on, with no worker.
    await agent_sessions.stop_agent(env.agg, env.sup, agent.id)
    await env.agg.cache.agents.update_managed_agent(agent.id, enabled=True, state="failed")
    await _queue(env, "Bug")
    assert await _advance(env) == 0
    (run,) = await _runs(env)
    assert run.status_text == "Triage bot stopped after an error"
    # Run (or Run again) is asking it to try once more.
    await env.agg.cache.automation_agents.end_agent_run(
        run.id, "failed", was=("queued",), reason="x", at=env.agg.clock().isoformat()
    )
    again = await runs.run_again(env.agg, env.wake, env.sup, run.id)
    assert {r.id: r.status for r in await _settled(env)}[again] == "done"


async def test_run_works_when_the_first_try_to_start_it_fails(
    asked: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, agent = asked
    await _automation(env, agent.id)
    await _queue(env, "Bug")
    (run,) = await _runs(env)

    async def busy(*args: Any) -> int:
        raise DatabaseBusyError("locked")

    with monkeypatch.context() as patched:
        patched.setattr(runs, "advance", busy)
        await runs.approve_run(env.agg, env.wake, env.sup, run.id)
    assert {r.status for r in await _settled(env)} == {"done"}


async def test_an_item_purged_while_its_prompt_is_written_leaves_nothing(
    asked: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, agent = asked
    await _automation(env, agent.id)
    render = delivery.render_for

    async def purged_meanwhile(agg: Any, draft: Any, ctx: Any) -> Any:
        done = await render(agg, draft, ctx)
        await env.agg.archive_item(ItemId(ctx.item_id))
        await purge_items(env.agg, [ctx.item_id])
        return done

    monkeypatch.setattr(delivery, "render_for", purged_meanwhile)
    await _queue(env, "Salary")
    assert await _runs(env) == []
