"""Managed agents through the service: keys, names, folders, delete, turns and events."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from notesmcp.agent_sessions.managed import TOKEN_KEY, token_source
from notesmcp.agent_sessions.supervisor import Supervisor
from notesmcp.agents import messaging
from notesmcp.agents.messaging import LOOPBACK_PREFIX
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache._agent_sessions import StoredTurn
from notesmcp.config import Settings
from notesmcp.core.errors import (
    ConfigError,
    ConflictError,
    LocalOnlyError,
    NotFoundError,
    ValidationError,
)
from notesmcp.credentials.store import CredentialStore
from notesmcp.security import api_keys as ak
from notesmcp.services import agent_chats
from notesmcp.services import agent_sessions as svc
from tests.agent_sessions.fake_runtime import FakeRuntime, Script, SwitchingRuntime
from tests.databases import make_cache

KNOWN = frozenset({"send_message", "receive_messages", "ack_messages", "find"})


NOW = "2026-12-13T09:00:00+00:00"


class Env:
    def __init__(self, agg: AggregatorService, tmp: Path) -> None:
        self.agg = agg
        self.tmp = tmp
        self.wake = WakeRegistry()
        self.script = Script()
        self.codex = Script()
        self.hermes = Script()
        self.sup = Supervisor(
            agg,
            wake=self.wake,
            mcp_url="http://127.0.0.1:8765/mcp",
            state_root=tmp / "agents",
            runtimes={
                "claude": lambda cfg: FakeRuntime(cfg, self.script),
                "codex": lambda cfg: FakeRuntime(cfg, self.codex),
                "hermes": lambda cfg: SwitchingRuntime(cfg, self.hermes),
                "opencode": lambda cfg: FakeRuntime(cfg, self.script),
            },
        )

    async def create(self, name: str = "Planner", **over: Any) -> svc.AgentView:
        folder = self.tmp / "work"
        folder.mkdir(exist_ok=True)
        values: dict[str, Any] = {
            "name": name,
            "runtime": "claude",
            "workdir": str(folder),
            "known_actions": KNOWN,
            "local": True,
        }
        values.update(over)
        return await svc.create_agent(self.agg, self.sup, **values)


@pytest.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    agg = AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key="agent-sessions-svc-key"),
    )
    e = Env(agg, tmp_path)
    await e.sup.start()
    yield e
    await e.sup.stop()
    await cache.close()


async def until(check: Callable[[], Any], timeout: float = 15) -> Any:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        value = check()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.05)


async def test_create_mints_a_key_without_the_inbox_tools(env: Env) -> None:
    view = await env.create()
    key = next(k for k in await ak.list_keys(env.agg.cache) if k.prefix == view.key_prefix)
    assert (key.kind, key.scope) == ("agent", "write")
    assert key.actions is not None
    assert set(key.actions) == {"send_message", "find"}
    agent = await env.agg.cache.agents.get_agent(view.key_prefix)
    assert agent["display_name"] == "Planner"


async def test_create_keeps_the_key_encrypted_and_starts_it(env: Env) -> None:
    view = await env.create()
    token = await env.agg.credential_store.get(token_source(view.id), TOKEN_KEY)
    assert token is not None and view.key_prefix in token
    stored = await env.agg.cache.get_credential(token_source(view.id), TOKEN_KEY)
    assert token.encode() not in stored
    row = await env.agg.cache.agents.get_managed_agent(view.id)
    assert token not in repr(row)
    await until(lambda: env.sup.state_of(view.id) == "idle")
    assert env.script.configs[0].mcp_token == token


@pytest.mark.parametrize("steps", range(6))
async def test_a_stop_in_the_same_moment_as_a_message_ends_the_agent(env: Env, steps: int) -> None:
    """On Python 3.11 the stop was lost and the agent ran on."""
    view = await env.create()
    await until(lambda: env.sup.state_of(view.id) == "idle")
    await asyncio.sleep(0.05)
    task = env.sup._workers[view.id][1]
    env.wake.wake(view.key_prefix)
    for _ in range(steps):
        await asyncio.sleep(0)
    task.cancel()
    done, _ = await asyncio.wait([task], timeout=5)
    if not done:
        task.cancel()
    assert done


async def test_a_ready_agent_says_it_is_running(env: Env) -> None:
    view = await env.create()
    await until(lambda: env.sup.state_of(view.id) == "idle")
    ready = await svc.get_agent(env.agg, env.sup, view.id, local=True)
    assert ready.state_text == "Running"


async def test_the_view_says_since_when_and_until_when_a_limit_lasts(env: Env) -> None:
    view = await env.create()
    await until(lambda: env.sup.state_of(view.id) == "idle")
    running = await svc.get_agent(env.agg, env.sup, view.id, local=True)
    assert running.state_since is not None and running.resume_at is None
    await env.agg.cache.agents.update_managed_agent(
        view.id, state="limited", resume_at="2026-12-14T14:30:00+00:00"
    )
    limited = await svc.get_agent(env.agg, env.sup, view.id, local=True)
    assert (limited.state, limited.state_text) == ("limited", "Usage limit")
    assert limited.resume_at == "2026-12-14T14:30:00+00:00"
    assert limited.state_since is not None and limited.state_since >= running.state_since
    await env.agg.cache.agents.update_managed_agent(view.id, state="idle")
    assert (await svc.get_agent(env.agg, env.sup, view.id, local=True)).resume_at is None


async def test_create_answers_the_view(env: Env) -> None:
    view = await env.create(model=" opus ", permission_mode="edit")
    assert (view.runtime_label, view.permission_mode, view.model) == ("Claude Code", "edit", "opus")
    assert view.state_text in svc.STATE_TEXT.values()
    assert view.paused == ()


@pytest.mark.parametrize(
    ("over", "field"),
    [
        ({"workdir": "relative/folder"}, "workdir"),
        ({"name": "  "}, "name"),
        ({"name": "x" * 65}, "name"),
        ({"runtime": "gpt"}, "runtime"),
        ({"permission_mode": "root"}, "permission_mode"),
        ({"role": "two\nlines"}, "role"),
        ({"role": "x" * 121}, "role"),
    ],
)
async def test_create_checks_its_input(env: Env, over: dict[str, Any], field: str) -> None:
    with pytest.raises(ValidationError) as caught:
        await env.create(**over)
    assert caught.value.field == field
    assert await ak.list_keys(env.agg.cache) == []


async def test_workdir_must_exist(env: Env) -> None:
    with pytest.raises(ValidationError) as caught:
        await env.create(workdir=str(env.tmp / "missing"))
    assert caught.value.field == "workdir"
    assert "There is no folder" in str(caught.value.reason)


@pytest.mark.parametrize(
    ("runtime", "local_only"),
    [("claude", False), ("codex", True), ("hermes", True), ("opencode", False)],
)
async def test_only_this_computer_adds_a_runtime_that_runs_commands(
    env: Env, runtime: str, local_only: bool
) -> None:
    """Codex and Hermes run commands without asking this server (approvalPolicy "never" /
    code+terminal tools), so only this computer may add one — a remote or phone admin key cannot.
    Claude and OpenCode ask before each command, so a remote admin key may add them."""
    if local_only:
        with pytest.raises(LocalOnlyError):
            await env.create(name=f"A-{runtime}", runtime=runtime, local=False)
    else:
        view = await env.create(name=f"A-{runtime}", runtime=runtime, local=False)
        assert view.runtime == runtime


def test_codex_is_declared_as_running_commands_without_asking() -> None:
    from notesmcp.agent_sessions import runtime_registry

    assert runtime_registry.get("codex").asks_before_commands is False


def test_a_workdir_cannot_hold_the_servers_own_keys_or_data(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    settings = Settings(sqlite_path=data / "notes.db")
    # A folder that contains the data directory (database, attachments, agent state) is refused,
    # as is the data directory itself: an agent reads everything under its workdir.
    for bad in (tmp_path, data):
        with pytest.raises(ValidationError) as caught:
            svc.checked_workdir(str(bad), settings)
        assert caught.value.field == "workdir"
    # A drive root and the home folder are too broad (they hold ~/.ssh, ~/.aws, etc.).
    with pytest.raises(ValidationError):
        svc.checked_workdir(str(Path(tmp_path.anchor)), settings)
    with pytest.raises(ValidationError):
        svc.checked_workdir(str(Path.home()), settings)
    # A plain project folder beside the data directory is fine.
    proj = tmp_path / "proj"
    proj.mkdir()
    assert svc.checked_workdir(str(proj), settings) == str(proj.resolve())


async def test_duplicate_name_in_any_case_is_a_conflict(env: Env) -> None:
    await env.create("Planner")
    with pytest.raises(ConflictError):
        await env.create("planner")
    assert len(await ak.list_keys(env.agg.cache)) == 1


async def test_delete_while_working(env: Env) -> None:
    release = threading.Event()

    def stuck(text: str, n: int) -> str:
        release.wait(20)
        return "late"

    env.script.behaviour = stuck
    view = await env.create()
    first = await messaging.send(
        env.agg.cache, env.wake, from_prefix=LOOPBACK_PREFIX, to_prefix=view.key_prefix, body="a"
    )
    await until(lambda: env.sup.state_of(view.id) == "working")
    runtime = env.sup._workers[view.id][0].runtime
    await svc.delete_agent(env.agg, env.sup, view.id)
    release.set()
    assert runtime is not None and not runtime.alive
    assert await env.agg.cache.agents.get_managed_agent(view.id) is None
    assert await env.agg.cache.get_active_api_key(view.key_prefix) is None
    assert await env.agg.credential_store.get(token_source(view.id), TOKEN_KEY) is None
    unread = await messaging.recv(env.agg.cache, env.wake, recipient_prefix=view.key_prefix)
    assert [m.id for m in unread] == [first.id]
    assert not (env.tmp / "agents" / view.id).exists()


async def test_a_rename_messaging_refuses_leaves_the_agent_named_as_it_was(env: Env) -> None:
    """The managed name was saved before messaging checked it, so a refused name left the two
    disagreeing: the agent row renamed, its messaging name not."""
    first = await env.create("Reviewer")
    second = await env.create("Writer")
    with pytest.raises(ValidationError, match="already called"):
        await svc.update_agent(env.agg, env.sup, second.id, name="Reviewer.")
    row = await env.agg.cache.agents.get_managed_agent(second.id)
    agent = await env.agg.cache.agents.get_agent(second.key_prefix)
    assert row is not None and row.name == "Writer" and agent["display_name"] == "Writer"
    assert (await env.agg.cache.agents.get_managed_agent(first.id)).name == "Reviewer"  # type: ignore[union-attr]


async def test_a_refused_rename_leaves_a_running_agent_running(env: Env) -> None:
    """The restart stopped the worker before messaging refused the name, so the agent stayed
    down and its turn was cut off; the name is checked before anything stops."""
    await env.create("Reviewer")
    second = await env.create("Writer")
    await until(lambda: env.sup.state_of(second.id) == "idle")
    starts = len(env.script.configs)
    with pytest.raises(ValidationError, match="already called"):
        await svc.update_agent(env.agg, env.sup, second.id, name="Reviewer.", idle_s=60)
    assert env.sup.state_of(second.id) == "idle" and len(env.script.configs) == starts


async def test_update_restarts_a_running_agent_and_renames_it(env: Env) -> None:
    view = await env.create()
    await until(lambda: env.sup.state_of(view.id) == "idle")
    changed = await svc.update_agent(env.agg, env.sup, view.id, name="Writer", idle_s=60)
    assert (changed.name, changed.idle_s) == ("Writer", 60)
    await until(lambda: len(env.script.configs) == 2)
    agent = await env.agg.cache.agents.get_agent(view.key_prefix)
    assert agent["display_name"] == "Writer"


async def test_a_mode_or_model_change_reaches_a_switching_runtime_without_a_restart(
    env: Env,
) -> None:
    view = await env.create(runtime="hermes")
    await until(lambda: env.sup.state_of(view.id) == "idle")
    shown = await svc.get_agent(env.agg, env.sup, view.id, local=True)
    assert shown.switches_live and [m.id for m in shown.models] == ["fast", "deep"]
    changed = await svc.update_agent(
        env.agg, env.sup, view.id, permission_mode="edit", model="deep"
    )
    assert (changed.permission_mode, changed.model, changed.state) == ("edit", "deep", "idle")
    assert env.hermes.switches == [("edit", "deep")]
    await svc.update_agent(env.agg, env.sup, view.id, model="")
    assert env.hermes.switches[-1] == ("edit", None)
    assert len(env.hermes.configs) == 1 and env.hermes.stopped == 0


async def test_a_model_change_restarts_a_runtime_that_cannot_switch(env: Env) -> None:
    view = await env.create()
    await until(lambda: env.sup.state_of(view.id) == "idle")
    shown = await svc.get_agent(env.agg, env.sup, view.id, local=True)
    assert (shown.switches_live, shown.models) == (False, ())
    await svc.update_agent(env.agg, env.sup, view.id, model="haiku", permission_mode="edit")
    await until(lambda: len(env.script.configs) == 2)
    assert (env.script.configs[1].model, env.script.configs[1].permission_mode) == (
        "haiku", "edit",
    )  # fmt: skip


async def test_a_switching_agent_restarted_later_keeps_the_new_mode_and_model(env: Env) -> None:
    view = await env.create(runtime="hermes")
    await until(lambda: env.sup.state_of(view.id) == "idle")
    await svc.update_agent(env.agg, env.sup, view.id, permission_mode="full", model="fast")
    await env.sup.restart_agent(view.id)
    await until(lambda: len(env.hermes.configs) == 2)
    assert (env.hermes.configs[1].permission_mode, env.hermes.configs[1].model) == (
        "full", "fast",
    )  # fmt: skip


async def test_switching_the_runtime_starts_a_new_session_and_records_the_handoff(
    env: Env,
) -> None:
    view = await env.create(model="opus")
    await until(lambda: env.sup.state_of(view.id) == "idle")
    await env.agg.cache.agents.update_managed_agent(view.id, session_ref="claude-session")
    changed = await svc.update_agent(env.agg, env.sup, view.id, runtime="codex")
    assert (changed.runtime, changed.runtime_label, changed.model) == ("codex", "Codex", None)
    row = await env.agg.cache.agents.get_managed_agent(view.id)
    assert row is not None and row.session_ref is None
    assert row.settings["handoff"]["from"] == "Claude Code"
    await until(lambda: env.codex.configs)
    assert env.codex.configs[0].session_ref is None


async def test_a_role_saved_while_a_runtime_switch_waits_is_kept(env: Env) -> None:
    view = await env.create(role="Plans the launch")
    await until(lambda: env.sup.state_of(view.id) == "idle")
    stopping, release = threading.Event(), threading.Event()
    env.script.on_stop = lambda: (stopping.set(), release.wait(5))
    switch = asyncio.create_task(svc.update_agent(env.agg, env.sup, view.id, runtime="codex"))
    await until(stopping.is_set)
    await svc.update_agent(env.agg, env.sup, view.id, role="Reviews the tests")
    release.set()
    await switch
    row = await env.agg.cache.agents.get_managed_agent(view.id)
    assert row is not None and row.runtime == "codex"
    assert row.settings["role"] == "Reviews the tests"


async def test_ask_me_needs_a_runtime_that_can_ask(env: Env) -> None:
    view = await env.create(permission_mode="ask")
    assert view.permission_mode == "ask" and "ask" in view.modes
    with pytest.raises(ValidationError, match="Codex cannot ask you"):
        await env.create("Coder", runtime="codex", permission_mode="ask")
    # Switching an "ask" agent to a runtime that cannot ask is refused, not quietly downgraded.
    with pytest.raises(ValidationError, match="Codex cannot ask you"):
        await svc.update_agent(env.agg, env.sup, view.id, runtime="codex")
    coder = await env.create("Coder", runtime="codex")
    assert "ask" not in coder.modes
    with pytest.raises(ValidationError, match="Codex cannot ask you"):
        await svc.update_agent(env.agg, env.sup, coder.id, permission_mode="ask")
    statuses = {r.runtime: r.modes for r in svc.runtimes_status()}
    assert "ask" in statuses["claude"] and "ask" not in statuses["codex"]


async def test_a_model_given_with_the_switch_is_kept(env: Env) -> None:
    view = await env.create(model="opus")
    changed = await svc.update_agent(env.agg, env.sup, view.id, runtime="codex", model="gpt-5")
    assert changed.model == "gpt-5"


async def test_the_same_runtime_again_changes_nothing(env: Env) -> None:
    view = await env.create()
    await until(lambda: env.sup.state_of(view.id) == "idle")
    await env.agg.cache.agents.update_managed_agent(view.id, session_ref="claude-session")
    await svc.update_agent(env.agg, env.sup, view.id, runtime="claude")
    row = await env.agg.cache.agents.get_managed_agent(view.id)
    assert row is not None and row.session_ref == "claude-session"
    assert "handoff" not in row.settings


async def test_an_unknown_runtime_is_refused(env: Env) -> None:
    view = await env.create()
    with pytest.raises(ValidationError) as caught:
        await svc.update_agent(env.agg, env.sup, view.id, runtime="gemini")
    assert caught.value.field == "runtime"


async def test_update_checks_the_time_limits(env: Env) -> None:
    view = await env.create()
    with pytest.raises(ValidationError) as caught:
        await svc.update_agent(env.agg, env.sup, view.id, cap_s=5)
    assert caught.value.field == "cap_s"


async def test_without_a_supervisor_start_says_where_agents_run(env: Env) -> None:
    view = await env.create()
    with pytest.raises(ConfigError, match="notesmcp --web"):
        await svc.start_agent(env.agg, None, view.id)


async def test_unknown_agent_is_not_found(env: Env) -> None:
    with pytest.raises(NotFoundError):
        await svc.stop_agent(env.agg, env.sup, "nope")


async def test_paused_threads_show_and_resume(env: Env) -> None:
    view = await env.create()
    await messaging.register(env.agg.cache, prefix="nmcp_peer", display_name="Researcher")
    pair = "|".join(sorted(("nmcp_peer", view.key_prefix)))
    chat = await env.agg.cache.agents.ensure_pair_chat(
        "nmcp_peer", view.key_prefix, mode="auto", now=NOW
    )
    await env.agg.cache.agents.update_chat(chat.id, reply_count=20, paused_at=NOW)
    shown = await svc.get_agent(env.agg, env.sup, view.id, local=True)
    assert [(p.pair, p.peer, p.peer_name) for p in shown.paused] == [
        (pair, "nmcp_peer", "Researcher")
    ]
    await svc.resume_pair(env.agg, env.sup, pair)
    resumed = await env.agg.cache.agents.get_chat(chat.id)
    assert (resumed.paused_at, resumed.reply_count) == (None, 0)
    with pytest.raises(NotFoundError):
        await svc.resume_pair(env.agg, env.sup, pair)


async def test_resuming_a_pair_without_a_supervisor_tells_open_pages(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = await env.create()
    await messaging.register(env.agg.cache, prefix="nmcp_peer", display_name="Researcher")
    chat = await env.agg.cache.agents.ensure_pair_chat(
        "nmcp_peer", view.key_prefix, mode="auto", now=NOW
    )
    await env.agg.cache.agents.update_chat(chat.id, reply_count=20, paused_at=NOW)
    sent: list[dict[str, object]] = []

    async def publish(event: dict[str, object]) -> None:
        sent.append(event)

    monkeypatch.setattr(env.agg, "publish_event", publish)
    await svc.resume_pair(env.agg, None, "|".join(sorted(("nmcp_peer", view.key_prefix))))
    resumed = await env.agg.cache.agents.get_chat(chat.id)
    assert (resumed.paused_at, resumed.reply_count) == (None, 0)
    assert any(e.get("chat") == chat.id and e.get("change") == "status" for e in sent), sent


async def test_an_answered_message_ends_its_turn_done(env: Env) -> None:
    view = await env.create()
    await messaging.send(
        env.agg.cache, env.wake, from_prefix=LOOPBACK_PREFIX, to_prefix=view.key_prefix, body="a"
    )
    turns = await until(lambda: _ended(env, view.id))
    assert (turns[0].peer, turns[0].outcome) == (LOOPBACK_PREFIX, "done")
    assert turns[0].reply_message_id is not None


async def test_a_working_agent_says_since_when(env: Env) -> None:
    release = threading.Event()
    env.script.behaviour = lambda text, n: "late" if release.wait(20) else ""
    view = await env.create()
    assert view.working_since is None
    await messaging.send(
        env.agg.cache, env.wake, from_prefix=LOOPBACK_PREFIX, to_prefix=view.key_prefix, body="a"
    )
    await until(lambda: env.sup.state_of(view.id) == "working")
    working = await svc.get_agent(env.agg, env.sup, view.id, local=True)
    turns = await env.agg.cache.agents.list_agent_turns(view.id, after=None, limit=1)
    release.set()
    assert working.working_since == turns[0].started_at


async def test_deleting_an_agent_leaves_its_groups_working(env: Env) -> None:
    planner = await env.create("Planner")
    builder = await env.create("Builder")
    cache = env.agg.cache
    group = await agent_chats.create_group(
        env.agg, name="Team", members=[planner.key_prefix, builder.key_prefix]
    )
    held = await messaging.send_post(
        cache, env.wake, from_prefix=builder.key_prefix, to_prefixes=[planner.key_prefix],
        body="please review", chat_id=group.id,
    )  # fmt: skip
    assert held.held == "approval"
    await svc.delete_agent(env.agg, env.sup, builder.id)
    members = [m.prefix for m in await cache.agents.list_chat_members(group.id)]
    assert members == [planner.key_prefix]
    assert await cache.agents.count_held() == 0
    sent = await agent_chats.post_from_owner(
        env.agg, env.wake, owner_prefix=LOOPBACK_PREFIX, chat_id=group.id,
        body="status?", reply_to=None,
    )  # fmt: skip
    assert [m.to_prefix for m in sent.messages] == [planner.key_prefix]


@pytest.mark.parametrize("cleanup_fails", [False, True])
async def test_an_agent_that_started_but_could_not_be_answered_for_is_not_kept(
    env: Env, monkeypatch: pytest.MonkeyPatch, cleanup_fails: bool
) -> None:
    async def broken(*_: Any, **__: Any) -> None:
        raise ValidationError(field="database", reason="the read failed")

    async def also_broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(svc, "get_agent", broken)
    if cleanup_fails:
        monkeypatch.setattr(env.agg.credential_store, "delete", also_broken)
    # Why it was not added is what the caller hears, whatever the cleanup met.
    with pytest.raises(ValidationError, match="the read failed"):
        await env.create("Planner")
    assert all(k["revoked_at"] for k in await env.agg.cache.list_api_keys())
    left = await env.agg.cache.agents.list_managed_agents()
    assert [(a.name, a.enabled) for a in left] == ([("Planner", False)] if cleanup_fails else [])


async def test_a_delete_that_fails_part_way_leaves_the_agent_whole(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Before, the key was revoked and the memberships gone while the agent stayed listed.
    planner = await env.create("Planner")
    builder = await env.create("Builder")
    cache = env.agg.cache
    group = await agent_chats.create_group(
        env.agg, name="Team", members=[planner.key_prefix, builder.key_prefix]
    )

    async def broken(source: str, key: str) -> None:
        raise RuntimeError("disk full")

    store = env.agg.credential_store
    working = store.delete
    monkeypatch.setattr(store, "delete", broken)
    with pytest.raises(RuntimeError, match="disk full"):
        await svc.delete_agent(env.agg, env.sup, builder.id)
    members = {m.prefix for m in await cache.agents.list_chat_members(group.id)}
    assert members == {planner.key_prefix, builder.key_prefix}
    keys = {k["prefix"]: k for k in await cache.list_api_keys()}
    assert not keys[builder.key_prefix]["revoked_at"]
    assert await cache.agents.get_managed_agent(builder.id) is not None
    monkeypatch.setattr(store, "delete", working)
    await svc.delete_agent(env.agg, env.sup, builder.id)
    assert await cache.agents.get_managed_agent(builder.id) is None


async def test_an_untagged_message_skips_an_agent_whose_key_was_revoked(env: Env) -> None:
    planner = await env.create("Planner")
    builder = await env.create("Builder")
    cache = env.agg.cache
    group = await agent_chats.create_group(
        env.agg, name="Team", members=[planner.key_prefix, builder.key_prefix]
    )
    await ak.revoke(cache, prefix=builder.key_prefix)
    sent = await agent_chats.post_from_owner(
        env.agg, env.wake, owner_prefix=LOOPBACK_PREFIX, chat_id=group.id,
        body="status?", reply_to=None,
    )  # fmt: skip
    assert [m.to_prefix for m in sent.messages] == [planner.key_prefix]


async def _ended(env: Env, agent_id: str) -> list[StoredTurn] | None:
    turns = await env.agg.cache.agents.list_agent_turns(agent_id, after=None, limit=10)
    return turns if turns and turns[0].outcome != "working" else None


async def test_runtimes_report_a_missing_program(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        svc, "find_runtime_program", lambda r: None if r == "codex" else f"/bin/{r}"
    )
    status = {s.runtime: s for s in svc.runtimes_status()}
    assert status["codex"].available is False
    assert status["codex"].reason == "Codex (codex) is not installed on this computer"
    assert status["claude"].available and status["claude"].reason is None
    assert status["hermes"].label == "Hermes Agent"


async def test_state_changes_reach_the_event_stream(env: Env) -> None:
    async with env.agg.subscribe_events() as events:
        view = await env.create()
        seen: list[dict[str, Any]] = []

        async def idle_seen() -> bool:
            while not events.empty():
                seen.append(events.get_nowait())
            return any(e.get("id") == view.id and e.get("state") == "idle" for e in seen)

        await until(idle_seen)
    assert any(e.get("type") == "agent_session" and e.get("state") == "starting" for e in seen)


async def test_a_role_is_kept_and_changing_it_does_not_restart_the_agent(env: Env) -> None:
    view = await env.create(role="  Writes and runs tests ")
    assert view.role == "Writes and runs tests"
    await until(lambda: env.sup.state_of(view.id) == "idle")
    worker = env.sup._workers[view.id][0]
    changed = await svc.update_agent(env.agg, env.sup, view.id, role="Reviews changes")
    assert changed.role == "Reviews changes"
    # A restart swaps the worker before update_agent returns; the same one means none happened.
    assert env.sup._workers[view.id][0] is worker
    cleared = await svc.update_agent(env.agg, env.sup, view.id, role="")
    assert cleared.role is None
    assert env.sup._workers[view.id][0] is worker
    assert len(env.script.configs) == 1
