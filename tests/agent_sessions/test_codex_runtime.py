"""The Codex runtime against a fake app-server on a token-protected WebSocket."""

from __future__ import annotations

import json
import stat
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from websockets.sync.client import connect

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.runtime import Progress, RuntimeConfig, TurnError, TurnResult
from notesmcp.agent_sessions.runtimes.codex.runtime import CodexRuntime
from tests.agent_sessions.conftest import fake_program


def _config(tmp_path: Path, **over: object) -> RuntimeConfig:
    values: dict[str, object] = {
        "workdir": tmp_path,
        "state_dir": tmp_path / "state",
        "permission_mode": "read-only",
        "mcp_url": "http://127.0.0.1:8765/mcp",
        "mcp_token": "nmcp_abc.secret",
        "program": fake_program("fake_codex.py"),
    }
    values.update(over)
    return RuntimeConfig(**values)  # type: ignore[arg-type]


@pytest.fixture
def record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "record.jsonl"
    monkeypatch.setenv("FAKE_ARGV_FILE", str(path))
    return path


def _rows(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _requests(path: Path, method: str) -> list[dict[str, object]]:
    return [
        r["request"] for r in _rows(path) if "request" in r and r["request"]["method"] == method
    ]  # type: ignore[index]


def test_registered_as_codex() -> None:
    assert runtime_registry.factories()["codex"] is CodexRuntime


def test_two_turns_one_thread_reply_is_the_final_message(tmp_path: Path, record: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        first = rt.run_turn("hello", idle_s=10, cap_s=30)
        second = rt.run_turn("again", idle_s=10, cap_s=30)
    finally:
        rt.stop()
    assert (first.text, second.text) == ("1:hello", "2:again")
    assert first.session_ref == "codex-thread-1"
    assert len(_requests(record, "thread/start")) == 1


@pytest.mark.parametrize(
    ("mode", "sandbox"),
    [("read-only", "read-only"), ("edit", "workspace-write"), ("full", "danger-full-access")],
)
def test_sandbox_follows_the_mode(tmp_path: Path, record: Path, mode: str, sandbox: str) -> None:
    rt = CodexRuntime(_config(tmp_path, permission_mode=mode, model="gpt-x"))
    rt.start()
    rt.stop()
    params = _requests(record, "thread/start")[0]["params"]
    assert params == {"cwd": str(tmp_path), "sandbox": sandbox, "approvalPolicy": "never",
                      "model": "gpt-x"}  # fmt: skip


def test_this_server_is_an_mcp_server_with_the_key_in_env(tmp_path: Path, record: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    rt.stop()
    first = _rows(record)[0]
    argv = first["argv"]
    assert 'mcp_servers.notesmcp.url="http://127.0.0.1:8765/mcp"' in argv  # type: ignore[operator]
    assert 'mcp_servers.notesmcp.bearer_token_env_var="NOTESMCP_AGENT_TOKEN"' in argv  # type: ignore[operator]
    assert first["token_env"] == "nmcp_abc.secret"


def test_resume_and_a_lost_thread_starts_fresh(tmp_path: Path, record: Path) -> None:
    for ref, expected in (("codex-old", "codex-old"), ("gone", "codex-thread-1")):
        rt = CodexRuntime(_config(tmp_path, session_ref=ref))
        rt.start()
        rt.stop()
        assert rt.session_ref == expected


def test_a_usage_limit_is_its_own_error_with_the_full_windows_reset(tmp_path: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as limited:
            rt.run_turn("LIMIT", idle_s=10, cap_s=30)
        assert rt.run_turn("after", idle_s=10, cap_s=30).text
    finally:
        rt.stop()
    assert limited.value.kind == "limited"
    assert limited.value.message == "You've hit your usage limit. Try again later."
    assert limited.value.resume_at == datetime.fromtimestamp(1900000000, UTC)


def test_failed_turn_is_refused_and_silence_is_idle(tmp_path: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as refused:
            rt.run_turn("ERROR", idle_s=10, cap_s=30)
        assert (refused.value.kind, refused.value.message) == ("refused", "model refused")
        with pytest.raises(TurnError) as idle:
            rt.run_turn("SILENT", idle_s=1, cap_s=30)
        assert idle.value.kind == "idle"
    finally:
        rt.stop()


def test_crash_is_crashed(tmp_path: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("CRASH", idle_s=10, cap_s=30)
        assert caught.value.kind == "crashed"
    finally:
        rt.stop()


def test_sent_to_from_mcp_tool_calls(tmp_path: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        assert rt.run_turn("SEND:nmcp_bob", idle_s=10, cap_s=30).sent_to == frozenset({"nmcp_bob"})
    finally:
        rt.stop()


def test_attach_command_needs_the_token(tmp_path: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        command = rt.attach_command
        assert command is not None
        token = command.split(" ", 1)[0].split("=", 1)[1]
        url = command.split("--remote ", 1)[1].split(" ", 1)[0]
        assert "--remote-auth-token-env NOTESMCP_CODEX_TOKEN" in command
        with pytest.raises(Exception, match="401"):
            connect(url, additional_headers={"Authorization": "Bearer wrong"})
        connect(url, additional_headers={"Authorization": f"Bearer {token}"}).close()
    finally:
        rt.stop()
    assert rt.attach_command is None


def test_waits_for_a_persons_turn_from_an_attached_terminal(tmp_path: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        command = rt.attach_command
        assert command is not None
        token = command.split(" ", 1)[0].split("=", 1)[1]
        url = command.split("--remote ", 1)[1].split(" ", 1)[0]
        person = connect(url, additional_headers={"Authorization": f"Bearer {token}"})
        person.send(json.dumps({"id": 1, "method": "test/humanTurn", "params": {}}))
        person.recv(timeout=10)
        time.sleep(0.3)
        started = time.monotonic()
        result: list[str] = []
        worker = threading.Thread(
            target=lambda: result.append(rt.run_turn("hi", idle_s=10, cap_s=30).text)
        )
        worker.start()
        worker.join(timeout=20)
        assert result == ["1:hi"]
        assert time.monotonic() - started >= 1.0
        person.close()
    finally:
        rt.stop()


def _streamed(tmp_path: Path) -> tuple[TurnResult, list[Progress]]:
    seen: list[Progress] = []
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        result = rt.run_turn("STREAM", idle_s=10, cap_s=30, on_progress=seen.append)
    finally:
        rt.stop()
    return result, seen


def test_text_arrives_in_pieces_before_the_turn_ends(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    assert [p.text for p in seen if p.kind == "text"] == ["Hel", "lo"]


def test_thinking_is_reported_separately(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    assert [p.text for p in seen if p.kind == "thinking"] == ["Let me look"]


def test_tool_call_reports_a_running_then_done_step(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    steps = [(p.step_id, p.label, p.outcome) for p in seen if p.kind == "step"]
    assert steps == [
        ("x1", "Ran npm test", "running"),
        ("x1", "Ran npm test", "failed"),
        ("x2", "Edited src/a.py", "running"),
        ("x2", "Edited src/a.py", "done"),
    ]


def test_step_label_never_contains_tool_output(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path)
    assert not any("SECRET" in p.label or "SECRET" in p.text for p in seen)


def test_turn_result_text_unchanged_with_progress(tmp_path: Path) -> None:
    result, _ = _streamed(tmp_path)
    assert result.text == "Hello"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX file modes")
def test_the_socket_token_is_private_from_the_start(tmp_path: Path, record: Path) -> None:
    rt = CodexRuntime(_config(tmp_path))
    rt.start()
    try:
        token = tmp_path / "state" / "codex-ws-token"
        assert stat.S_IMODE(token.stat().st_mode) == 0o600
        assert stat.S_IMODE(token.parent.stat().st_mode) == 0o700
    finally:
        rt.stop()
