"""The Claude Code runtime against a fake ``claude`` that speaks stream-json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from notesmcp.agent_sessions.runtime import RuntimeConfig, TurnError
from notesmcp.agent_sessions.runtimes import RUNTIMES
from notesmcp.agent_sessions.runtimes.claude import ClaudeRuntime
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
    assert RUNTIMES["claude"] is ClaudeRuntime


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


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("read-only", ["--permission-mode", "dontAsk", "--allowedTools",
                       "Read,Grep,Glob,mcp__notesmcp"]),
        ("edit", ["--permission-mode", "dontAsk", "--allowedTools",
                  "Read,Grep,Glob,Edit,Write,NotebookEdit,mcp__notesmcp"]),
        ("full", ["--permission-mode", "bypassPermissions"]),
    ],
)  # fmt: skip
def test_permission_flags(tmp_path: Path, argv_file: Path, mode: str, expected: list[str]) -> None:
    rt = ClaudeRuntime(_config(tmp_path, permission_mode=mode))
    rt.start()
    rt.stop()
    argv = _argv(argv_file)
    start = argv.index("--permission-mode")
    assert argv[start : start + len(expected)] == expected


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
