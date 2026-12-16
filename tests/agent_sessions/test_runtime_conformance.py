"""Every registered runtime keeps the ``Runtime`` contract, run against its fake program.

A new runtime folder adds a fake to ``fakes/`` and a line to ``FAKES``; the fakes share one
script: ``<n>:<text>`` echoes, ``SILENT`` never answers, ``CRASH`` exits, ``ERROR`` refuses,
``SEND:<prefix>`` messages that agent, ``STREAM`` streams text and steps.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.runtime import (
    ProgramSearch,
    Progress,
    Runtime,
    RuntimeConfig,
    RuntimeSpec,
    TurnError,
)
from tests.agent_sessions.conftest import fake_program

FAKES = {"claude": "fake_claude.py", "codex": "fake_codex.py", "hermes": "fake_acp.py"}
SPECS = runtime_registry.specs()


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
