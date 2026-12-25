"""The ACP runtime (Hermes) against a fake ACP agent over stdio."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.runtime import (
    ProgramSearch,
    Progress,
    RuntimeConfig,
    ToolAnswer,
    ToolAsk,
    TurnError,
    TurnResult,
)
from notesmcp.agent_sessions.runtimes._acp import AcpRuntime, _tool_call
from notesmcp.agent_sessions.runtimes.hermes.runtime import HermesRuntime
from tests.agent_sessions.conftest import fake_program


def _config(tmp_path: Path, **over: object) -> RuntimeConfig:
    values: dict[str, object] = {
        "workdir": tmp_path,
        "state_dir": tmp_path / "state",
        "permission_mode": "read-only",
        "mcp_url": "http://127.0.0.1:8765/mcp",
        "mcp_token": "nmcp_abc.secret",
        "program": fake_program("fake_acp.py"),
    }
    values.update(over)
    return RuntimeConfig(**values)  # type: ignore[arg-type]


@pytest.fixture
def requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "requests.jsonl"
    monkeypatch.setenv("FAKE_ARGV_FILE", str(path))
    return path


def _sent(path: Path, method: str) -> list[dict[str, object]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if r.get("method") == method]


def _run(tmp_path: Path, *texts: str, **over: object) -> list[str]:
    rt = HermesRuntime(_config(tmp_path, **over))
    rt.start()
    try:
        return [rt.run_turn(t, idle_s=10, cap_s=30).text for t in texts]
    finally:
        rt.stop()


def test_a_refused_session_is_the_providers_sentence_and_leaves_no_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent that is not signed in answers session/new with an error (S8-02)."""
    monkeypatch.setenv("FAKE_SESSION_NEW_ERROR", "authentication required")
    rt = HermesRuntime(_config(tmp_path))
    try:
        with pytest.raises(TurnError, match="authentication required"):
            rt.start()
    finally:
        rt.stop()
    assert not rt.alive


def test_hermes_is_registered() -> None:
    rt = runtime_registry.factories()["hermes"](_config(Path(".")))
    assert isinstance(rt, AcpRuntime)
    assert rt.label == "Hermes Agent"


def test_two_turns_one_session_chunks_joined(tmp_path: Path, requests: Path) -> None:
    assert _run(tmp_path, "hello", "again") == ["1:hello", "2:again"]
    assert len(_sent(requests, "session/new")) == 1


def test_new_session_gets_this_server_with_the_key(tmp_path: Path, requests: Path) -> None:
    _run(tmp_path)
    params = _sent(requests, "session/new")[0]["params"]
    assert params["cwd"] == str(tmp_path)  # type: ignore[index]
    assert params["mcpServers"] == [{  # type: ignore[index]
        "type": "http",
        "name": "notesmcp",
        "url": "http://127.0.0.1:8765/mcp",
        "headers": [{"name": "Authorization", "value": "Bearer nmcp_abc.secret"}],
    }]  # fmt: skip
    init = _sent(requests, "initialize")[0]["params"]
    assert init["clientCapabilities"]["terminal"] is False  # type: ignore[index]


def test_resume_loads_the_session_and_ignores_replayed_history(
    tmp_path: Path, requests: Path
) -> None:
    rt = HermesRuntime(_config(tmp_path, session_ref="acp-old"))
    rt.start()
    try:
        assert rt.session_ref == "acp-old"
        assert rt.run_turn("hi", idle_s=10, cap_s=30).text == "1:hi"
    finally:
        rt.stop()
    assert _sent(requests, "session/new") == []


def test_a_session_that_cannot_load_starts_fresh(tmp_path: Path, requests: Path) -> None:
    rt = HermesRuntime(_config(tmp_path, session_ref="gone"))
    rt.start()
    rt.stop()
    assert rt.session_ref == "acp-session-1"


def test_idle_cancels_then_raises(tmp_path: Path, requests: Path) -> None:
    rt = HermesRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("SILENT", idle_s=1, cap_s=30)
        assert caught.value.kind == "idle"
    finally:
        rt.stop()
    assert len(_sent(requests, "session/cancel")) == 1


def test_error_answer_is_refused(tmp_path: Path) -> None:
    rt = HermesRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("ERROR", idle_s=10, cap_s=30)
        assert (caught.value.kind, caught.value.message) == ("refused", "provider refused")
    finally:
        rt.stop()


def test_crash_is_crashed(tmp_path: Path) -> None:
    rt = HermesRuntime(_config(tmp_path))
    rt.start()
    try:
        with pytest.raises(TurnError) as caught:
            rt.run_turn("CRASH", idle_s=10, cap_s=30)
        assert caught.value.kind == "crashed"
    finally:
        rt.stop()


@pytest.mark.parametrize(
    ("mode", "kind", "inside", "answer"),
    [
        ("read-only", "read", True, "yes"),
        ("read-only", "edit", True, "no"),
        ("read-only", "read", False, "no"),
        ("edit", "edit", True, "yes"),
        ("edit", "edit", False, "no"),
        ("edit", "execute", True, "no"),
        ("full", "execute", False, "yes"),
    ],
)
def test_permission_answers_follow_the_mode(
    tmp_path: Path, mode: str, kind: str, inside: bool, answer: str
) -> None:
    path = tmp_path / "a.txt" if inside else tmp_path.parent / "elsewhere.txt"
    assert _run(tmp_path, f"ASK:{kind}:{path}", permission_mode=mode) == [answer]


def test_a_new_mode_answers_the_next_permission_request(tmp_path: Path) -> None:
    rt = HermesRuntime(_config(tmp_path, permission_mode="read-only"))
    rt.start()
    try:
        ask = f"ASK:edit:{tmp_path / 'a.txt'}"
        assert rt.run_turn(ask, idle_s=10, cap_s=30).text == "no"
        rt.switch(permission_mode="edit", model=None)
        assert rt.run_turn(ask, idle_s=10, cap_s=30).text == "yes"
    finally:
        rt.stop()


def test_clearing_the_model_goes_back_to_the_one_the_session_began_with(tmp_path: Path) -> None:
    rt = HermesRuntime(_config(tmp_path, model="fake:two"))
    rt.start()
    try:
        assert rt.run_turn("MODEL", idle_s=10, cap_s=30).text == "fake:two"
        rt.switch(permission_mode="read-only", model=None)
        assert rt.run_turn("MODEL", idle_s=10, cap_s=30).text == "fake:one"
    finally:
        rt.stop()


def test_sent_to_from_send_message_tool_calls(tmp_path: Path) -> None:
    rt = HermesRuntime(_config(tmp_path))
    rt.start()
    try:
        assert rt.run_turn("SEND:nmcp_bob", idle_s=10, cap_s=30).sent_to == frozenset({"nmcp_bob"})
    finally:
        rt.stop()


def test_program_search_looks_in_extra_dirs(tmp_path: Path) -> None:
    program = tmp_path / ("fake-acp.exe" if __import__("sys").platform == "win32" else "fake-acp")
    program.write_text("", encoding="utf-8")
    search = ProgramSearch(commands=(("fake-acp", ("--acp",)),), extra_dirs=(tmp_path,))
    assert search.find() == (str(program), "--acp")
    assert ProgramSearch(commands=(("no-such-acp", ()),)).find() is None


def _streamed(tmp_path: Path, text: str) -> tuple[TurnResult, list[Progress]]:
    seen: list[Progress] = []
    rt = HermesRuntime(_config(tmp_path))
    rt.start()
    try:
        result = rt.run_turn(text, idle_s=10, cap_s=30, on_progress=seen.append)
    finally:
        rt.stop()
    return result, seen


def test_text_arrives_in_pieces_before_the_turn_ends(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path, "hello")
    assert [p.text for p in seen if p.kind == "text"] == ["1:", "hello"]


def test_thinking_is_reported_separately(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path, "hello")
    assert [p.text for p in seen if p.kind == "thinking"] == ["thinking"]


def test_tool_call_reports_a_running_then_done_step(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path, "STREAM")
    steps = [(p.step_id, p.label, p.outcome) for p in seen if p.kind == "step"]
    assert steps == [
        ("c1", "Read src/login.js", "running"),
        ("c1", "Read src/login.js", "done"),
        ("c2", "Ran npm test", "running"),
        ("c2", "Ran npm test", "failed"),
    ]


def test_helpers_sent_off_show_as_a_started_helper_step(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path, "DELEGATE")
    steps = [(p.label, p.outcome, p.helper) for p in seen if p.kind == "step"]
    # Hermes runs them in the background, so the step says they were started, not that they ran.
    assert steps == [
        ("Started 2 helpers: Check the web pages", "running", True),
        ("Started 2 helpers: Check the web pages", "done", False),
    ]


def test_a_turn_the_agent_ran_on_its_own_is_kept_apart_from_the_answer(tmp_path: Path) -> None:
    result, _ = _streamed(tmp_path, "LATE")
    # Hermes reports a background helper's result as a turn of its own, as the next prompt arrives.
    assert (result.earlier, result.text) == (("Helper says: alpha-done",), "Your answer")


def test_a_message_sent_in_a_turn_the_agent_ran_on_its_own_is_not_this_answers(
    tmp_path: Path,
) -> None:
    result, _ = _streamed(tmp_path, "LATESEND:nmcp_owner")
    # Else the worker reads the prompted answer as already sent and never posts it.
    assert (result.earlier, result.text) == (("Helper says: done",), "Your answer")
    assert result.sent_to == frozenset()


@pytest.mark.parametrize(
    ("prompt", "answer"),
    [("STEPS", "Checking. It printed x."), ("TITLED", "Half and the rest")],
)
def test_one_turns_answer_stays_one_answer(tmp_path: Path, prompt: str, answer: str) -> None:
    result, _ = _streamed(tmp_path, prompt)
    assert (result.earlier, result.text) == ((), answer)


def test_step_label_never_contains_tool_output(tmp_path: Path) -> None:
    _, seen = _streamed(tmp_path, "STREAM")
    assert not any("SECRET" in p.label or "SECRET" in p.text for p in seen)


def test_turn_result_text_unchanged_with_progress(tmp_path: Path) -> None:
    result, _ = _streamed(tmp_path, "hello")
    assert result.text == "1:hello"


def test_ask_mode_puts_the_permission_request_to_the_person(tmp_path: Path) -> None:
    asked: list[ToolAsk] = []

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(allow=len(asked) == 1)

    rt = HermesRuntime(_config(tmp_path, permission_mode="ask"))
    rt.start()
    try:
        rt.set_asker(person)
        path = tmp_path / "a.txt"
        assert rt.run_turn(f"ASK:execute:{path}", idle_s=10, cap_s=30).text == "yes"
        assert rt.run_turn(f"ASK:edit:{path}", idle_s=10, cap_s=30).text == "no"
        assert rt.run_turn(f"ASK:read:{path}", idle_s=10, cap_s=30).text == "yes"
        assert len(asked) == 2 and asked[0].detail == str(path)
    finally:
        rt.stop()


def test_time_waiting_for_the_person_does_not_count_against_the_turn(tmp_path: Path) -> None:
    def slow_person(ask: ToolAsk) -> ToolAnswer:
        time.sleep(2.5)
        return ToolAnswer(True)

    rt = HermesRuntime(_config(tmp_path, permission_mode="ask"))
    rt.start()
    try:
        rt.set_asker(slow_person)
        assert rt.run_turn(f"ASK:edit:{tmp_path / 'a.txt'}", idle_s=10, cap_s=2).text == "yes"
    finally:
        rt.stop()


def test_an_edit_named_only_in_its_diff_is_still_checked_against_the_folder(
    tmp_path: Path,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    rt = HermesRuntime(_config(work, permission_mode="edit"))
    rt.start()
    try:
        outside = tmp_path / "elsewhere.txt"
        assert rt.run_turn(f"EDIT:{outside}", idle_s=10, cap_s=30).text == "deny"
        assert rt.run_turn("EDIT:note.txt", idle_s=10, cap_s=30).text == "allow_once"
        assert rt.run_turn("EDIT:../elsewhere.txt", idle_s=10, cap_s=30).text == "deny"
    finally:
        rt.stop()


def test_ask_mode_names_the_file_hermes_wants_to_edit(tmp_path: Path) -> None:
    asked: list[ToolAsk] = []

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(allow=True)

    rt = HermesRuntime(_config(tmp_path, permission_mode="ask"))
    rt.start()
    try:
        rt.set_asker(person)
        path = tmp_path / "note.txt"
        assert rt.run_turn(f"EDIT:{path}", idle_s=10, cap_s=30).text == "allow_once"
        assert asked == [ToolAsk(f"Edit {path}", str(path))]
    finally:
        rt.stop()


@pytest.mark.parametrize(
    ("tool_call", "notesmcp"),
    [
        ({"kind": "other", "title": "mcp_notesmcp_send_message"}, True),
        # A filename or other display text that names the server is not its tool.
        ({"kind": "edit", "title": "Edit /tmp/notesmcp-outside.txt",
          "locations": [{"path": "/tmp/notesmcp-outside.txt"}]}, False),
        ({"kind": "other", "title": "Write notesmcp notes"}, False),
        ({"kind": "other", "title": "mcp_notesmcp_send_message",
          "rawInput": {"path": "/tmp/x.txt"}}, False),
    ],
)  # fmt: skip
def test_only_a_notesmcp_tool_by_name_skips_the_permission_check(
    tool_call: dict[str, object], notesmcp: bool
) -> None:
    assert _tool_call(tool_call).notesmcp is notesmcp
