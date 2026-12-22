"""The Claude Code runtime against a fake ``claude`` that speaks stream-json."""

from __future__ import annotations

import json
import stat
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.runtime import (
    Progress,
    RuntimeConfig,
    ToolAnswer,
    ToolAsk,
    TurnError,
    TurnResult,
)
from notesmcp.agent_sessions.runtimes.claude.runtime import ClaudeRuntime
from tests.agent_sessions.conftest import fake_program


def _config(tmp_path: Path, **over: object) -> RuntimeConfig:
    values: dict[str, object] = {
        "workdir": tmp_path,
        "state_dir": tmp_path / "state",
        "permission_mode": "read-only",
        "mcp_url": "http://127.0.0.1:8765/mcp",
        "mcp_token": "nmcp_abc.secret",
        "program": fake_program("fake_claude.py"),
    }
    values.update(over)
    return RuntimeConfig(**values)  # type: ignore[arg-type]


@pytest.fixture
def argv_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_ARGV_FILE", str(path))
    return path


def _argv(path: Path) -> list[str]:
    return json.loads(path.read_text(encoding="utf-8").splitlines()[-1])


def test_registered_as_claude() -> None:
    assert runtime_registry.factories()["claude"] is ClaudeRuntime


def test_two_turns_one_process(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        first = rt.run_turn("hello", idle_s=10, cap_s=30)
        pid = rt.pid
        second = rt.run_turn("again", idle_s=10, cap_s=30)
        assert (first.text, second.text) == ("1:hello", "2:again")
        assert rt.pid == pid
        assert rt.session_ref == "fake-session-1"
        assert second.session_ref == "fake-session-1"
    finally:
        rt.stop()
    assert rt.alive is False


def test_resume_passes_the_session(tmp_path: Path, argv_file: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path, session_ref="s-42"))
    rt.start()
    try:
        assert rt.run_turn("hi", idle_s=10, cap_s=30).session_ref == "s-42"
    finally:
        rt.stop()
    argv = _argv(argv_file)
    assert argv[argv.index("--resume") + 1] == "s-42"


def test_mcp_config_points_at_this_server_with_the_key(tmp_path: Path, argv_file: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    rt.stop()
    argv = _argv(argv_file)
    assert "--strict-mcp-config" in argv
    config = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text(encoding="utf-8"))
    server = config["mcpServers"]["notesmcp"]
    assert server == {
        "type": "http",
        "url": "http://127.0.0.1:8765/mcp",
        "headers": {"Authorization": "Bearer nmcp_abc.secret"},
    }


def test_tools_are_asked_of_this_process(tmp_path: Path, argv_file: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path, permission_mode="full"))
    rt.start()
    rt.stop()
    argv = _argv(argv_file)
    start = argv.index("--permission-mode")
    assert argv[start : start + 6] == [
        "--permission-mode", "default", "--permission-prompt-tool", "stdio",
        "--allowedTools", "mcp__notesmcp",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("mode", "tool", "inside", "answer"),
    [
        ("read-only", "Read", True, "allow"),
        ("read-only", "Write", True, "deny"),
        ("read-only", "Read", False, "deny"),
        ("edit", "Write", True, "allow"),
        ("edit", "Write", False, "deny"),
        ("edit", "Bash", True, "deny"),
        ("full", "Bash", False, "allow"),
        ("read-only", "mcp__notesmcp__send_message", True, "allow"),
    ],
)
def test_permission_answers_follow_the_mode(
    tmp_path: Path, mode: str, tool: str, inside: bool, answer: str
) -> None:
    path = tmp_path / "a.txt" if inside else tmp_path.parent / "elsewhere.txt"
    rt = ClaudeRuntime(_config(tmp_path, permission_mode=mode))
    rt.start()
    try:
        assert rt.run_turn(f"ASK:{tool}:{path}", idle_s=10, cap_s=30).text == answer
    finally:
        rt.stop()


def test_a_new_mode_answers_the_next_tool_without_a_restart(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path, permission_mode="read-only"))
    rt.start()
    try:
        ask = f"ASK:Write:{tmp_path / 'a.txt'}"
        assert rt.run_turn(ask, idle_s=10, cap_s=30).text == "deny"
        pid = rt.pid
        rt.switch(permission_mode="edit", model=None)
        assert rt.run_turn(ask, idle_s=10, cap_s=30).text == "allow"
        assert rt.pid == pid
    finally:
        rt.stop()


def test_models_come_from_initialize(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        assert [(m.id, m.name, m.description) for m in rt.models()] == [
            ("fake-one", "Fake One", "The first"), ("fake-two", "Fake Two", "The second"),
        ]  # fmt: skip
    finally:
        rt.stop()


def test_clearing_the_model_goes_back_to_the_default(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path, model="fake-two"))
    rt.start()
    try:
        assert rt.run_turn("MODEL", idle_s=10, cap_s=30).text == "fake-two"
        rt.switch(permission_mode="read-only", model=None)
        assert rt.run_turn("MODEL", idle_s=10, cap_s=30).text == "default"
    finally:
        rt.stop()


def test_model_flag_only_when_set(tmp_path: Path, argv_file: Path) -> None:
    for model in (None, "haiku"):
        rt = ClaudeRuntime(_config(tmp_path, model=model))
        rt.start()
        rt.stop()
        argv = _argv(argv_file)
        assert ("--model" in argv) is (model is not None)


def test_garbage_lines_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_GARBAGE", "1")
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        assert rt.run_turn("hello", idle_s=10, cap_s=30).text == "1:hello"
    finally:
        rt.stop()


def test_idle_raises_turn_error_idle(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("SILENT", idle_s=1, cap_s=30)
        assert caught.value.kind == "idle"
    finally:
        rt.stop()


def test_cap_raises_turn_error_cap(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("SILENT", idle_s=30, cap_s=1)
        assert caught.value.kind == "cap"
    finally:
        rt.stop()


def test_result_is_error_raises_refused(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("ERROR", idle_s=10, cap_s=30)
        assert (caught.value.kind, caught.value.message) == ("refused", "model refused")
        assert rt.run_turn("after", idle_s=10, cap_s=30).text == "2:after"
    finally:
        rt.stop()


def test_a_usage_limit_is_its_own_error_with_the_reset_time(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as limited:
            rt.run_turn("LIMIT", idle_s=10, cap_s=30)
        with pytest.raises(TurnError) as old:
            rt.run_turn("OLD_LIMIT", idle_s=10, cap_s=30)
        with pytest.raises(TurnError) as refused:
            rt.run_turn("ERROR", idle_s=10, cap_s=30)
    finally:
        rt.stop()
    assert limited.value.kind == "limited"
    assert limited.value.resume_at == datetime.fromtimestamp(1900000000, UTC)
    assert (old.value.kind, old.value.resume_at) == (
        "limited",
        datetime.fromtimestamp(1900003600, UTC),
    )
    # A limit seen on an earlier turn does not turn a later, different error into one.
    assert (refused.value.kind, refused.value.resume_at) == ("refused", None)


def test_crash_raises_crashed(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("CRASH", idle_s=10, cap_s=30)
        assert caught.value.kind == "crashed"
        assert rt.alive is False
    finally:
        rt.stop()


def test_sent_to_lists_send_message_calls(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        assert rt.run_turn("SEND:nmcp_bob", idle_s=10, cap_s=30).sent_to == frozenset({"nmcp_bob"})
        assert rt.run_turn("plain", idle_s=10, cap_s=30).sent_to == frozenset()
    finally:
        rt.stop()


def test_missing_program_raises_crashed_with_its_name(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path, program=("/no/such/claude-program",)))
    with pytest.raises(TurnError) as caught:
        rt.start()
    assert caught.value.kind == "crashed"
    assert "claude-program" in caught.value.message


def _streamed(tmp_path: Path) -> tuple[TurnResult, list[Progress]]:
    seen: list[Progress] = []
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        result = rt.run_turn("STREAM", idle_s=10, cap_s=30, on_progress=seen.append)
    finally:
        rt.stop()
    return result, seen


def test_partial_messages_are_asked_for(tmp_path: Path, argv_file: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    rt.stop()
    assert "--include-partial-messages" in _argv(argv_file)


def test_text_arrives_in_pieces_before_the_turn_ends(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    assert [p.text for p in seen if p.kind == "text"] == ["Hel", "lo ", "there"]


def test_thinking_is_reported_separately(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    assert [p.text for p in seen if p.kind == "thinking"] == ["Let me look"]


def test_tool_call_reports_a_running_then_done_step(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    steps = [(p.step_id, p.label, p.outcome) for p in seen if p.kind == "step"]
    assert steps == [
        ("tu1", "Read src/login.js", "running"),
        ("tu1", "Read src/login.js", "done"),
        ("tu2", "Ran npm test npm run lint", "running"),
        ("tu2", "Ran npm test npm run lint", "failed"),
    ]


def test_step_label_never_contains_tool_output(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    assert not any("SECRET" in p.label or "SECRET" in p.text for p in seen)


def test_turn_result_text_unchanged_with_progress(tmp_path: Path) -> None:
    result, _ = _streamed(tmp_path)
    assert result.text == "Hello there"


def test_ask_mode_puts_the_tool_call_to_the_person(tmp_path: Path) -> None:
    asked: list[ToolAsk] = []
    answers = iter([ToolAnswer(True), ToolAnswer(False, "not now")])

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return next(answers)

    rt = ClaudeRuntime(_config(tmp_path, permission_mode="ask"))
    rt.start()
    try:
        rt.set_asker(person)
        outside = tmp_path.parent / "elsewhere.txt"
        assert rt.run_turn(f"ASK:Write:{outside}", idle_s=10, cap_s=30).text == "allow"
        assert rt.run_turn(f"ASK:Write:{outside}", idle_s=10, cap_s=30).text == "deny"
        assert rt.run_turn(f"ASK:Read:{tmp_path / 'a.txt'}", idle_s=10, cap_s=30).text == "allow"
        assert [(a.label, a.detail) for a in asked] == [(f"Edit {outside}", str(outside))] * 2
    finally:
        rt.stop()


def test_ask_mode_without_anyone_to_ask_refuses(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path, permission_mode="ask"))
    rt.start()
    try:
        assert rt.run_turn(f"ASK:Write:{tmp_path / 'a.txt'}", idle_s=10, cap_s=30).text == "deny"
    finally:
        rt.stop()


def test_time_waiting_for_the_person_does_not_count_against_the_turn(tmp_path: Path) -> None:
    def slow_person(ask: ToolAsk) -> ToolAnswer:
        time.sleep(2.5)
        return ToolAnswer(True)

    rt = ClaudeRuntime(_config(tmp_path, permission_mode="ask"))
    rt.start()
    try:
        rt.set_asker(slow_person)
        ask = f"ASK:Write:{tmp_path / 'a.txt'}"
        assert rt.run_turn(ask, idle_s=10, cap_s=2).text == "allow"
    finally:
        rt.stop()


def test_a_model_change_while_one_is_being_set_is_sent_next_turn(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    sending = rt._control

    def control(request_id: str, request: dict[str, object]) -> dict[str, object]:
        answer = sending(request_id, request)
        if request.get("model") == "fake-two":
            # The person picks another model while the first change is on its way.
            rt.switch(permission_mode="read-only", model="fake-one")
        return answer

    rt._control = control  # type: ignore[method-assign]
    try:
        rt.switch(permission_mode="read-only", model="fake-two")
        assert rt.run_turn("MODEL", idle_s=10, cap_s=30).text == "fake-two"
        assert rt.run_turn("MODEL", idle_s=10, cap_s=30).text == "fake-one"
    finally:
        rt.stop()


def test_helpers_run_inside_the_turn(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        # Without it Claude Code moves helpers to the background, where they outlive the turn.
        assert rt.run_turn("ENV", idle_s=10, cap_s=30).text == "1"
    finally:
        rt.stop()


def test_a_helper_and_its_own_steps_are_reported(tmp_path: Path) -> None:
    seen: list[Progress] = []
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        result = rt.run_turn("HELPERS", idle_s=10, cap_s=30, on_progress=seen.append)
    finally:
        rt.stop()
    steps = [(p.step_id, p.label, p.outcome, p.helper, p.parent) for p in seen if p.kind == "step"]
    assert steps == [
        ("tu-h1", "Helper: Check the web pages", "running", True, ""),
        ("tu-h2", "Helper: Check the app", "running", True, ""),
        ("tu-c1", "Ran npm test", "running", False, "tu-h1"),
        ("tu-c2", "Ran gradle test", "running", False, "tu-h2"),
        ("tu-c1", "Ran npm test", "done", False, ""),
        ("tu-c2", "Ran gradle test", "done", False, ""),
        ("tu-h1", "Helper: Check the web pages", "done", False, ""),
        ("tu-h2", "Helper: Check the app", "failed", False, ""),
    ]
    # Only the agent's own answer is the reply, never a helper's report.
    assert result.text == "Both done"


def test_a_helpers_tool_question_names_the_helper(tmp_path: Path) -> None:
    asked: list[ToolAsk] = []

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(True)

    rt = ClaudeRuntime(_config(tmp_path, permission_mode="ask"))
    rt.start()
    try:
        rt.set_asker(person)
        assert rt.run_turn("HELPER_ASK", idle_s=10, cap_s=30).text == "allow"
    finally:
        rt.stop()
    assert [a.label for a in asked] == ["Run rm -rf build (helper: Check the web pages)"]


def test_stopping_a_turn_stops_its_helper(tmp_path: Path) -> None:
    seen: list[Progress] = []
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    errors: list[TurnError] = []

    def turn() -> None:
        try:
            rt.run_turn("HELPER_SLOW", idle_s=10, cap_s=60, on_progress=seen.append)
        except TurnError as e:
            errors.append(e)

    thread = threading.Thread(target=turn, daemon=True)
    try:
        thread.start()
        deadline = time.monotonic() + 10
        while not any(p.parent for p in seen) and time.monotonic() < deadline:
            time.sleep(0.05)
        rt.interrupt()
        thread.join(10)
        assert [e.kind for e in errors] == ["stopped"]
        ends = [(p.step_id, p.outcome) for p in seen if p.kind == "step" and p.helper is False]
        assert ("tu-h1", "stopped") in ends
        assert rt.run_turn("after", idle_s=10, cap_s=30).text == "2:after"
    finally:
        rt.stop()


def test_output_after_a_turn_never_answers_the_next_one(tmp_path: Path) -> None:
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    try:
        assert rt.run_turn("LEFTOVER", idle_s=10, cap_s=30).text == "first"
        time.sleep(0.5)
        # The stale result is dropped, not taken as this turn's answer.
        assert rt.run_turn("hello", idle_s=10, cap_s=30).text == "2:hello"
        # Its question was refused: nobody would see an answer to it.
        assert rt.run_turn("STALE?", idle_s=10, cap_s=30).text == "deny"
    finally:
        rt.stop()


def test_no_settings_file_or_hook_of_the_person_or_the_folder_applies(
    tmp_path: Path, argv_file: Path
) -> None:
    # Their allow rules would run tools the mode never sees, and a hook runs on every tool call.
    rt = ClaudeRuntime(_config(tmp_path))
    rt.start()
    rt.stop()
    argv = _argv(argv_file)
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert json.loads(argv[argv.index("--settings") + 1]) == {"disableAllHooks": True}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX file modes")
def test_the_mcp_config_holding_the_agents_key_is_private(tmp_path: Path) -> None:
    path = Path(ClaudeRuntime(_config(tmp_path))._mcp_config_file())
    assert "nmcp_abc.secret" in path.read_text(encoding="utf-8")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
