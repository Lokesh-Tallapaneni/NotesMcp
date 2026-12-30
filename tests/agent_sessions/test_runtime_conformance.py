"""Every registered runtime keeps the ``Runtime`` contract, run against its fake program.

A new runtime folder adds a fake to ``fakes/`` and a line to ``FAKES``; the fakes share one
script: ``<n>:<text>`` echoes, ``SILENT`` never answers, ``CRASH`` exits, ``ERROR`` refuses,
``SEND:<prefix>`` messages that agent, ``STREAM`` streams text and steps, and in a runtime that
declares ``INTERRUPT``, ``SLOW`` streams until ``interrupt()`` stops it; in one that declares
``SWITCH``, the fake offers two models (the second ends in ``two``) and ``MODEL`` answers with
the one in use; in one that declares ``ASK``, ``RUN:<command>`` asks before running it and
answers ``ran`` or ``refused``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.runtime import (
    CAPABILITY_PROTOCOLS,
    AsksPerson,
    Interruptible,
    ProgramSearch,
    Progress,
    Runtime,
    RuntimeCapability,
    RuntimeConfig,
    RuntimeSpec,
    Switchable,
    ToolAnswer,
    ToolAsk,
    TurnError,
)
from tests.agent_sessions.conftest import fake_program

FAKES = {
    "claude": "fake_claude.py",
    "codex": "fake_codex.py",
    "hermes": "fake_acp.py",
    "opencode": "fake_opencode.py",
}
SPECS = runtime_registry.specs()
INTERRUPTIBLE = [s for s in SPECS if RuntimeCapability.INTERRUPT in s.capabilities]
SWITCHABLE = [s for s in SPECS if RuntimeCapability.SWITCH in s.capabilities]
ASKING = [s for s in SPECS if RuntimeCapability.ASK in s.capabilities]


def _config(tmp_path: Path, spec: RuntimeSpec, *, fake: bool = True) -> RuntimeConfig:
    return RuntimeConfig(
        workdir=tmp_path,
        state_dir=tmp_path / "state",
        permission_mode="read-only",
        mcp_url="http://127.0.0.1:8765/mcp",
        mcp_token="nmcp_abc.secret",
        program=fake_program(FAKES[spec.name]) if fake else None,
    )


@pytest.fixture(params=SPECS, ids=[s.name for s in SPECS])
def spec(request: pytest.FixtureRequest) -> RuntimeSpec:
    value: RuntimeSpec = request.param
    return value


@pytest.fixture
def runtime(tmp_path: Path, spec: RuntimeSpec) -> Iterator[Runtime]:
    rt = spec.load()(_config(tmp_path, spec))
    rt.start()
    try:
        yield rt
    finally:
        rt.stop()


def test_every_runtime_has_a_fake() -> None:
    assert set(FAKES) == set(runtime_registry.names())


def test_turns_share_one_session(runtime: Runtime) -> None:
    first = runtime.run_turn("hello", idle_s=10, cap_s=30)
    second = runtime.run_turn("again", idle_s=10, cap_s=30)
    assert (first.text, second.text) == ("1:hello", "2:again")
    assert first.session_ref and second.session_ref == first.session_ref == runtime.session_ref


def test_streams_text_and_steps(runtime: Runtime) -> None:
    seen: list[Progress] = []
    runtime.run_turn("STREAM", idle_s=10, cap_s=30, on_progress=seen.append)
    assert any(p.kind == "text" and p.text for p in seen)
    steps = [p for p in seen if p.kind == "step"]
    assert steps and all(p.step_id and p.label for p in steps)


def test_reports_who_it_messaged(runtime: Runtime) -> None:
    assert runtime.run_turn("SEND:nmcp_bob", idle_s=10, cap_s=30).sent_to == {"nmcp_bob"}


def test_a_refused_turn_is_refused(runtime: Runtime) -> None:
    with pytest.raises(TurnError) as e:
        runtime.run_turn("ERROR", idle_s=10, cap_s=30)
    assert e.value.kind == "refused"


def test_a_silent_turn_is_idle(runtime: Runtime) -> None:
    with pytest.raises(TurnError) as e:
        runtime.run_turn("SILENT", idle_s=1, cap_s=30)
    assert e.value.kind == "idle"


def test_a_crash_is_crashed(runtime: Runtime) -> None:
    with pytest.raises(TurnError) as e:
        runtime.run_turn("CRASH", idle_s=10, cap_s=30)
    assert e.value.kind == "crashed"
    # A socket closes a moment before its process has ended.
    deadline = time.monotonic() + 10
    while runtime.alive and time.monotonic() < deadline:
        time.sleep(0.02)
    assert runtime.alive is False


def test_stop_ends_the_process(runtime: Runtime) -> None:
    assert runtime.alive
    runtime.stop()
    assert runtime.alive is False


def test_a_missing_program_names_it(
    tmp_path: Path, spec: RuntimeSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ProgramSearch, "find", lambda self: None)
    rt = spec.load()(_config(tmp_path, spec, fake=False))
    with pytest.raises(TurnError) as e:
        rt.start()
    assert (e.value.kind, e.value.message) == ("crashed", spec.missing_text())


@pytest.mark.parametrize("capability", list(RuntimeCapability))
def test_a_spec_declares_what_its_runtime_implements(
    tmp_path: Path, spec: RuntimeSpec, capability: RuntimeCapability
) -> None:
    runtime = spec.load()(_config(tmp_path, spec))
    implemented = isinstance(runtime, CAPABILITY_PROTOCOLS[capability])
    assert implemented == (capability in spec.capabilities)


def _slow_turn(runtime: Runtime) -> tuple[threading.Thread, threading.Event, list[TurnError]]:
    writing, errors = threading.Event(), list[TurnError]()

    def sink(progress: Progress) -> None:
        if progress.kind == "text":
            writing.set()

    def turn() -> None:
        try:
            runtime.run_turn("SLOW", idle_s=10, cap_s=60, on_progress=sink)
        except TurnError as e:
            errors.append(e)

    thread = threading.Thread(target=turn, daemon=True)
    thread.start()
    return thread, writing, errors


@pytest.mark.parametrize("spec", INTERRUPTIBLE, ids=[s.name for s in INTERRUPTIBLE])
def test_interrupt_stops_the_turn_and_keeps_the_session(tmp_path: Path, spec: RuntimeSpec) -> None:
    runtime = spec.load()(_config(tmp_path, spec))
    runtime.start()
    try:
        assert spec.can(RuntimeCapability.INTERRUPT, runtime)
        assert isinstance(runtime, Interruptible)
        thread, writing, errors = _slow_turn(runtime)
        assert writing.wait(10)
        asked = time.monotonic()
        runtime.interrupt()
        thread.join(10)
        assert not thread.is_alive()
        assert time.monotonic() - asked < 5
        assert [e.kind for e in errors] == ["stopped"]
        assert runtime.alive
        assert runtime.run_turn("after", idle_s=10, cap_s=30).text == "2:after"
    finally:
        runtime.stop()


@pytest.mark.parametrize("spec", INTERRUPTIBLE, ids=[s.name for s in INTERRUPTIBLE])
def test_interrupt_between_turns_does_nothing(tmp_path: Path, spec: RuntimeSpec) -> None:
    runtime = spec.load()(_config(tmp_path, spec))
    runtime.start()
    try:
        assert isinstance(runtime, Interruptible)
        runtime.interrupt()
        assert runtime.run_turn("hello", idle_s=10, cap_s=30).text == "1:hello"
    finally:
        runtime.stop()


@pytest.mark.parametrize("spec", SWITCHABLE, ids=[s.name for s in SWITCHABLE])
def test_a_new_model_answers_the_next_turn_in_the_same_session(
    tmp_path: Path, spec: RuntimeSpec
) -> None:
    rt = spec.load()(_config(tmp_path, spec))
    rt.start()
    try:
        assert isinstance(rt, Switchable)
        offered = rt.models()
        assert len(offered) == 2 and all(m.id and m.name for m in offered)
        before = rt.run_turn("MODEL", idle_s=10, cap_s=30)
        rt.switch(permission_mode="edit", model=offered[1].id)
        after = rt.run_turn("MODEL", idle_s=10, cap_s=30)
        assert after.text == offered[1].id != before.text
        assert after.session_ref == before.session_ref
    finally:
        rt.stop()


@pytest.mark.parametrize("spec", SWITCHABLE, ids=[s.name for s in SWITCHABLE])
def test_a_model_the_provider_refuses_fails_the_turn_in_words(
    tmp_path: Path, spec: RuntimeSpec
) -> None:
    rt = spec.load()(_config(tmp_path, spec))
    rt.start()
    try:
        assert isinstance(rt, Switchable)
        rt.switch(permission_mode="read-only", model="no-such-model")
        with pytest.raises(TurnError) as caught:
            rt.run_turn("MODEL", idle_s=10, cap_s=30)
        assert caught.value.kind == "refused" and "no-such-model" in caught.value.message
        rt.switch(permission_mode="read-only", model=rt.models()[0].id)
        assert rt.run_turn("MODEL", idle_s=10, cap_s=30).text == rt.models()[0].id
    finally:
        rt.stop()


@pytest.mark.parametrize("spec", ASKING, ids=[s.name for s in ASKING])
def test_ask_mode_puts_a_command_to_the_person_and_keeps_their_answer(
    tmp_path: Path, spec: RuntimeSpec
) -> None:
    asked: list[ToolAsk] = []
    answers = iter([True, False])

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(allow=next(answers), reason="not now")

    rt = spec.load()(_config(tmp_path, spec))
    rt.start()
    try:
        assert isinstance(rt, AsksPerson) and isinstance(rt, Switchable)
        rt.switch(permission_mode="ask", model=None)
        rt.set_asker(person)
        assert rt.run_turn("RUN:npm test", idle_s=10, cap_s=30).text == "ran"
        assert rt.run_turn("RUN:npm test", idle_s=10, cap_s=30).text == "refused"
        assert [(a.label, a.detail) for a in asked] == [("Run npm test", "npm test")] * 2
        # Read-only never asks: the command is refused by the mode itself.
        rt.switch(permission_mode="read-only", model=None)
        assert rt.run_turn("RUN:npm test", idle_s=10, cap_s=30).text == "refused"
        assert len(asked) == 2
    finally:
        rt.stop()


def test_ask_needs_switch_so_the_mode_can_change_live() -> None:
    for spec in ASKING:
        assert RuntimeCapability.SWITCH in spec.capabilities, spec.name
