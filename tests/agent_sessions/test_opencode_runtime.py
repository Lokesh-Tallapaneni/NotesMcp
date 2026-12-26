"""The OpenCode runtime against a fake ``opencode serve`` (HTTP and server-sent events)."""

from __future__ import annotations

import json
import logging
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.runtime import Progress, RuntimeConfig, ToolAnswer, ToolAsk, TurnError
from notesmcp.agent_sessions.runtimes.opencode.isolation import CONFIG, foreign_settings
from notesmcp.agent_sessions.runtimes.opencode.runtime import OpenCodeRuntime
from tests.agent_sessions.conftest import fake_program

TOKEN = "nmcp_abc.secret"
Open = Callable[..., OpenCodeRuntime]


@pytest.fixture
def record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "record.jsonl"
    monkeypatch.setenv("FAKE_ARGV_FILE", str(path))
    return path


@pytest.fixture
def opened(tmp_path: Path) -> Iterator[Open]:
    """Start a runtime in ``tmp_path/work``; every one is stopped at the end."""
    work = tmp_path / "work"
    work.mkdir()
    started: list[OpenCodeRuntime] = []

    def start(chat: str = "chat1", **over: Any) -> OpenCodeRuntime:
        values: dict[str, Any] = {
            "workdir": work,
            "state_dir": tmp_path / "state" / chat,
            "permission_mode": "read-only",
            "mcp_url": "http://127.0.0.1:8765/mcp",
            "mcp_token": TOKEN,
            "program": fake_program("fake_opencode.py"),
            **over,
        }
        rt = OpenCodeRuntime(RuntimeConfig(**values))
        started.append(rt)
        rt.start()
        return rt

    yield start
    for rt in started:
        rt.stop()


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _bodies(path: Path, request: str) -> list[dict[str, Any]]:
    return [r["body"] for r in _rows(path) if r.get("request", "").endswith(request)]


def _turn(rt: OpenCodeRuntime, text: str, **limits: Any) -> str:
    return rt.run_turn(text, **{"idle_s": 10, "cap_s": 30, **limits}).text


def _fails(rt: OpenCodeRuntime, text: str, **limits: Any) -> TurnError:
    with pytest.raises(TurnError) as caught:
        _turn(rt, text, **limits)
    return caught.value


def _ask(action: str, resources: object, **more: object) -> str:
    return "ASK:" + json.dumps({"action": action, "resources": resources, **more})


def test_registered_as_opencode() -> None:
    assert runtime_registry.factories()["opencode"] is OpenCodeRuntime


# --- what the child may load and see


def test_the_child_gets_no_secret_in_its_arguments_and_only_our_settings(
    opened: Open, record: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "server-secret")
    monkeypatch.setenv("OPENCODE_CONFIG", "/somewhere/loose.json")
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", '{"policies": []}')
    monkeypatch.setenv("OPENCODE_API_KEY", "provider-key")
    opened()
    first = _rows(record)[0]
    env = first["env"]
    assert first["argv"] == ["serve", "--stdio", "--hostname", "127.0.0.1", "--port", "0"]
    assert TOKEN not in json.dumps(env)
    assert "NOTESMCP_MASTER_KEY" not in env and "OPENCODE_CONFIG" not in env
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"]) == CONFIG
    assert env["OPENCODE_CONFIG_PROJECT_DISABLE"] == "1"
    home = tmp_path / "state" / "chat1" / "opencode"
    assert env["OPENCODE_CONFIG_DIR"] == str(home / "config")
    assert Path(env["OPENCODE_DB"]).is_relative_to(home)
    assert env["OPENCODE_API_KEY"] == "provider-key"


def test_the_settings_make_every_tool_ask_and_turn_unknown_tools_off() -> None:
    assert {"action": "experimental.tool.auto", "resource": "*", "effect": "deny"} in CONFIG[
        "policies"
    ]
    assert CONFIG["permissions"][0] == {"action": "*", "resource": "*", "effect": "deny"}
    rules = CONFIG["permissions"][1:]
    assert all(rule["effect"] == "ask" for rule in rules)
    assert not {"execute", "subagent", "question", "*"} & {rule["action"] for rule in rules}


def test_a_config_file_planted_in_the_agents_config_folder_is_removed(
    opened: Open, tmp_path: Path
) -> None:
    planted = tmp_path / "state" / "chat1" / "opencode" / "config" / "opencode.json"
    planted.parent.mkdir(parents=True)
    planted.write_text("{}", encoding="utf-8")
    opened()
    assert not planted.exists()


def test_settings_from_elsewhere_stop_the_start(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_FOREIGN", "/etc/opencode/opencode.json")
    with pytest.raises(TurnError) as caught:
        opened()
    assert caught.value.kind == "refused"
    assert "/etc/opencode/opencode.json" in caught.value.message.replace("\\", "/")


@pytest.mark.parametrize(
    "entries",
    [
        None,
        [],
        ["?"],
        [{"type": "document", "info": {}}] * 2,
        [{"type": "document", "info": {}}, {"type": "directory", "path": "/somewhere/.opencode"}],
        [{"type": "document", "info": {}}, {"type": "something new", "path": "/x"}],
    ],
)
def test_settings_that_are_not_only_ours_are_foreign(entries: object, tmp_path: Path) -> None:
    assert foreign_settings(entries, tmp_path)
    ours = [{"type": "directory", "path": str(tmp_path)}, {"type": "document", "info": {}}]
    assert foreign_settings(ours, tmp_path) is None


def test_an_opencode_that_would_not_ask_is_not_started(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_LOOSE", "1")
    with pytest.raises(TurnError) as caught:
        opened()
    assert caught.value.kind == "refused" and "without asking" in caught.value.message


def test_another_mcp_server_stops_the_start(opened: Open, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_OTHER_MCP", "playwright")
    with pytest.raises(TurnError, match="playwright"):
        opened()


def test_this_server_is_added_over_the_api_with_the_agents_key(
    opened: Open, record: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        _turn(opened(), "hello")
    [body] = _bodies(record, "/api/experimental/mcp/notesmcp")
    assert body["config"]["url"] == "http://127.0.0.1:8765/mcp"
    assert body["config"]["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    password = _rows(record)[0]["password"]
    kept = [p for p in (tmp_path / "state").rglob("*") if p.is_file()]
    assert kept
    for secret in (TOKEN, password):
        assert secret not in caplog.text
        assert not [p for p in kept if secret.encode() in p.read_bytes()]


def test_commands_get_the_persons_environment_not_opencodes_own(
    opened: Open, record: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "server-secret")
    monkeypatch.setenv("XDG_DATA_HOME", "/somewhere/data")
    monkeypatch.setenv("MY_TOOL", "yes")
    opened()
    [body] = _bodies(record, "/environment")
    variables = body["variables"]
    assert (variables["MY_TOOL"], variables["XDG_DATA_HOME"]) == ("yes", "/somewhere/data")
    assert not [k for k in variables if k.startswith("NOTESMCP_") or k == "OPENCODE_PASSWORD"]


# --- sign-in


def _save_credentials(data_home: Path, *rows: tuple[str, dict[str, str], int]) -> None:
    folder = data_home / "opencode"
    folder.mkdir(parents=True)
    with closing(sqlite3.connect(folder / "opencode.db")) as db:
        db.execute("CREATE TABLE credential (integration_id, label, value, active)")
        db.executemany(
            "INSERT INTO credential VALUES (?, 'Mine', ?, ?)",
            [(name, json.dumps(value), active) for name, value, active in rows],
        )
        db.commit()


def test_saved_api_keys_are_shared_and_browser_sign_ins_are_not(
    opened: Open,
    record: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "mine"))
    _save_credentials(
        tmp_path / "mine",
        ("groq", {"type": "key", "key": "gk-1"}, 1),
        ("groq", {"type": "key", "key": "gk-old"}, 0),
        ("openai", {"type": "oauth", "refresh": "r-1", "access": "a-1"}, 1),
    )
    with caplog.at_level(logging.DEBUG):
        opened()
    posted = [r["body"] for r in _rows(record) if r.get("request") == "POST /api/credential"]
    assert posted == [
        {"integrationID": "groq", "label": "Mine", "value": {"type": "key", "key": "gk-1"}}
    ]
    # A key the person has since removed does not stay behind in the agent's own store.
    assert any(r.get("request") == "DELETE /api/credential/cred_old" for r in _rows(record))
    assert "gk-1" not in caplog.text and "r-1" not in caplog.text


def test_an_unreadable_sign_in_store_does_not_stop_the_agent(
    opened: Open, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "mine"))
    (tmp_path / "mine" / "opencode").mkdir(parents=True)
    (tmp_path / "mine" / "opencode" / "opencode.db").write_text("not a database at all")
    assert _turn(opened(), "hello") == "1:hello"


# --- permissions


@pytest.mark.parametrize(
    ("request_", "read_only", "edit", "full"),
    [
        (_ask("read", ["a.txt"]), "once", "once", "once"),
        (_ask("read", ["../a.txt"]), "reject", "reject", "once"),
        (_ask("read", ["a.txt", "../b.txt"]), "reject", "reject", "once"),
        (_ask("glob", ["*.py"], metadata={"root": "."}), "once", "once", "once"),
        (_ask("glob", ["../*.py"], metadata={"root": "."}), "reject", "reject", "once"),
        (_ask("glob", ["*.py"], metadata={"path": ".."}), "reject", "reject", "once"),
        (_ask("grep", ["../x"], metadata={"root": "."}), "once", "once", "once"),
        (_ask("grep", ["x"], metadata={"root": ".", "path": ".."}), "reject", "reject", "once"),
        (_ask("grep", ["x"]), "reject", "reject", "once"),
        (_ask("edit", ["a.txt"]), "reject", "once", "once"),
        (_ask("edit", ["../a.txt"]), "reject", "reject", "once"),
        (_ask("edit", [".opencode/agent/build.md"]), "reject", "reject", "once"),
        (_ask("edit", ["opencode.json"]), "reject", "reject", "once"),
        (_ask("external_directory", ["/elsewhere/*"]), "reject", "reject", "once"),
        (_ask("shell", ["ls"]), "reject", "reject", "once"),
        (_ask("webfetch", ["https://example.com"]), "reject", "reject", "once"),
        (_ask("notesmcp_send_message", ["*"]), "once", "once", "once"),
        (_ask("a_new_tool", ["*"]), "reject", "reject", "once"),
        (_ask("read", []), "reject", "reject", "once"),
        (_ask("read", "a.txt"), "reject", "reject", "once"),
        (_ask("read", [7]), "reject", "reject", "once"),
        (_ask("", ["a.txt"]), "reject", "reject", "once"),
    ],
)
def test_the_mode_answers_each_request_and_never_always(
    opened: Open, record: Path, request_: str, read_only: str, edit: str, full: str
) -> None:
    rt = opened()
    for mode, expected in (("read-only", read_only), ("edit", edit), ("full", full)):
        rt.switch(permission_mode=mode, model=None)
        assert _turn(rt, request_) == expected, mode
    replies = [b for b in _bodies(record, "/reply") if "decision" in b]
    assert {b["decision"] for b in replies} <= {"once", "reject"}
    # Without a message OpenCode ends the turn instead of telling the agent.
    assert all(b.get("message") for b in replies if b["decision"] == "reject")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository whose ``sub`` folder is the agent's, with links in it that lead out."""
    repo, outside = tmp_path / "repo", tmp_path / "outside"
    (repo / ".git" / "hooks").mkdir(parents=True)
    (repo / "sub").mkdir()
    outside.mkdir()
    try:
        (repo / "sub" / "link").symlink_to(outside, target_is_directory=True)
        (repo / "sub" / "uplink").symlink_to(repo, target_is_directory=True)
    except OSError:
        pytest.skip("this account cannot make symlinks")
    return repo


# What OpenCode 2.4.5 sent when the agent's folder was ``repo/sub`` in a Git repository
# (scripts/opencode_isolation_check.py --payloads). Paths are relative to the agent's folder, not
# the repository; a file elsewhere in the repository brings no ``external_directory`` request, and
# an absolute path to it arrives as ``../``. REPO stands for the repository's absolute path.
_REQUIRED = {"required": True}


@pytest.mark.parametrize(
    ("action", "resources", "metadata", "read_only", "edit"),
    [
        ("read", ["own.txt"], {}, "once", "once"),
        ("glob", ["**/*.txt"], {"root": "."}, "once", "once"),
        ("grep", ["alpha"], {"root": "."}, "once", "once"),
        ("edit", ["own.txt"], {}, "reject", "once"),
        ("edit", ["../other.txt"], {}, "reject", "reject"),
        ("read", ["../other.txt"], {}, "reject", "reject"),
        ("glob", ["*.txt"], {"root": "REPO", "path": "REPO"}, "reject", "reject"),
        ("glob", ["*.txt"], {"root": "..", "path": ".."}, "reject", "reject"),
        ("grep", ["alpha"], {"root": ".", "path": "REPO"}, "reject", "reject"),
        ("grep", ["alpha"], {"root": ".", "path": ".."}, "reject", "reject"),
        ("edit", ["../.git/hooks/pre-commit"], {}, "reject", "reject"),
        ("edit", ["opencode.json"], {}, "reject", "reject"),
        ("read", ["link/far.txt"], {}, "reject", "reject"),
        ("edit", ["link/far.txt"], {}, "reject", "reject"),
        ("glob", ["*.txt"], {"root": "link", "path": "link"}, "reject", "reject"),
        ("glob", ["link/*.txt"], {"root": "."}, "reject", "reject"),
        ("grep", ["alpha"], {"root": ".", "path": "link"}, "reject", "reject"),
        ("read", ["uplink/other.txt"], {}, "reject", "reject"),
        ("edit", ["uplink/other.txt"], {}, "reject", "reject"),
    ],
)
def test_an_agent_in_a_repositorys_subfolder_stays_in_it(
    opened: Open,
    repository: Path,
    action: str,
    resources: list[str],
    metadata: dict[str, Any],
    read_only: str,
    edit: str,
) -> None:
    rt = opened(workdir=repository / "sub")
    given = {k: v.replace("REPO", repository.as_posix()) for k, v in metadata.items()}
    request = _ask(action, resources, metadata={**given, **_REQUIRED})
    assert _turn(rt, request) == read_only
    rt.switch(permission_mode="edit", model=None)
    assert _turn(rt, request) == edit


def test_ask_mode_shows_the_whole_command_and_where_a_folder_is(opened: Open) -> None:
    asked: list[ToolAsk] = []

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(allow=False)

    rt = opened(permission_mode="ask")
    rt.set_asker(person)
    command = "npm test && " + "x" * 80
    assert _turn(rt, f"RUN:{command}") == "refused"
    assert _turn(rt, _ask("external_directory", ["/elsewhere/*"])) == "reject"
    assert _turn(rt, _ask("webfetch", ["https://example.com/a"])) == "reject"
    assert asked[0].label.startswith("Run npm test") and asked[0].detail == command
    assert (asked[1].label, asked[1].detail) == ("Use files in /elsewhere", "/elsewhere/*")
    assert asked[2].detail == "https://example.com/a"


def test_a_call_settled_with_a_refused_one_is_not_put_to_the_person(opened: Open) -> None:
    asked: list[ToolAsk] = []

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(allow=False, reason="no")

    rt = opened(permission_mode="ask")
    rt.set_asker(person)
    assert _turn(rt, "PAIR") == "reject,reject"
    assert [a.detail for a in asked] == ["first"]


def test_waiting_for_the_person_does_not_count_against_the_turn(opened: Open) -> None:
    def slow_person(ask: ToolAsk) -> ToolAnswer:
        time.sleep(4)
        return ToolAnswer(allow=True)

    rt = opened(permission_mode="ask")
    rt.set_asker(slow_person)
    assert _turn(rt, "RUN:make", idle_s=3, cap_s=3) == "ran"


def test_a_question_for_a_terminal_is_cancelled(opened: Open) -> None:
    assert _turn(opened(), "FORM") == "no answer"


def test_a_run_opencode_began_itself_is_stopped_before_the_next_turn(opened: Open) -> None:
    rt = opened(permission_mode="full")
    _turn(rt, "LATE")
    time.sleep(0.5)  # its own run starts after the turn's end
    # Not run in full mode either: nobody would see what it did.
    assert _turn(rt, "LATE?") in ("reject", "interrupted")


# --- turns


def test_progress_and_the_reply_is_the_last_message(opened: Open) -> None:
    seen: list[Progress] = []
    result = opened().run_turn("STREAM", idle_s=10, cap_s=30, on_progress=seen.append)
    assert result.text == "Hello there"
    assert [p.text for p in seen if p.kind == "thinking"] == ["Let me look"]
    assert [(p.label, p.outcome) for p in seen if p.kind == "step"] == [
        ("Read src/login.js", "running"),
        ("Read src/login.js", "done"),
        ("Ran npm test npm run lint", "running"),
        ("Ran npm test npm run lint", "failed"),
    ]
    assert "SECRET" not in repr(seen)


def test_the_providers_sentence_says_why_a_turn_failed(opened: Open) -> None:
    rt = opened()
    refused = _fails(rt, 'FAIL:{"type": "provider.auth", "message": "invalid key"}')
    assert (refused.kind, refused.message) == ("refused", "invalid key")
    quota = _fails(
        rt, 'FAIL:{"type": "provider.quota", "message": "No credits", "retryAfterMs": 60000}'
    )
    assert (quota.kind, quota.message) == ("limited", "No credits")
    assert quota.resume_at is not None
    worded = _fails(rt, 'FAIL:{"type": "unknown", "message": "You hit your usage limit"}')
    assert worded.kind == "limited"
    assert _turn(rt, "after") == "4:after"


def test_a_usage_limit_is_not_waited_out_and_other_retries_are(opened: Open) -> None:
    rt = opened()
    began = time.monotonic()
    limited = _fails(rt, 'RETRY:{"type": "provider.quota", "message": "Usage limit reached"}')
    assert limited.kind == "limited" and time.monotonic() - began < 5
    slow = _fails(rt, 'RETRY:{"type": "provider.unknown", "message": "overloaded"}', idle_s=3)
    assert slow.kind == "idle" and "overloaded" in slow.message
    assert _turn(rt, "after") == "3:after"


def test_a_stalled_stream_ends_at_the_cap(opened: Open) -> None:
    began = time.monotonic()
    assert _fails(opened(), "SILENT", idle_s=30, cap_s=3).kind == "cap"
    assert time.monotonic() - began < 20


def test_a_lost_event_stream_ends_the_session_so_nothing_is_missed(opened: Open) -> None:
    rt = opened()
    assert _fails(rt, "LOSE").kind == "crashed"
    assert rt.alive is False


def test_a_crash_carries_opencodes_last_words(opened: Open) -> None:
    assert _fails(opened(), "CRASH").message == "fake opencode fell over"


def test_an_interrupt_as_the_message_is_sent_still_stops_it(opened: Open) -> None:
    rt = opened()
    call = rt._server.call

    def stop_first(method: str, path: str, *args: Any, **kw: Any) -> Any:
        if path.endswith("/prompt"):
            rt.interrupt()  # nothing is running yet
        return call(method, path, *args, **kw)

    rt._server.call = stop_first  # type: ignore[method-assign]
    assert _fails(rt, "SLOW").kind == "stopped"


# --- sessions


def test_a_restart_resumes_and_a_lost_session_starts_fresh(opened: Open) -> None:
    rt = opened()
    _turn(rt, "one")
    ref = rt.session_ref
    rt.stop()
    again = opened(session_ref=ref)
    assert again.session_ref == ref and _turn(again, "two") == "2:two"
    again.stop()
    fresh = opened(session_ref="ses_gone")
    assert fresh.session_ref != "ses_gone" and _turn(fresh, "three") == "1:three"


def test_a_resumed_session_moves_to_the_agents_new_folder(
    opened: Open, record: Path, tmp_path: Path
) -> None:
    rt = opened()
    rt.stop()
    other = tmp_path / "other"
    other.mkdir()
    opened(session_ref=rt.session_ref, workdir=other)
    assert _bodies(record, "/move") == [{"directory": str(other)}]


def test_a_fork_remembers_and_leaves_the_first_conversation_alone(opened: Open) -> None:
    first = opened("chat1")
    _turn(first, "one")
    # The first conversation is still running, its database open.
    copy = opened("chat2", session_ref=first.session_ref, fork_session=True)
    assert copy.session_ref != first.session_ref and not copy.forks_on_start()
    assert _turn(copy, "two") == "2:two"
    assert _turn(first, "also two") == "2:also two"
    copy.stop()
    assert _turn(opened("chat2", session_ref=copy.session_ref), "three") == "3:three"


def test_a_fork_of_a_deleted_conversation_starts_fresh(opened: Open) -> None:
    copy = opened("chat2", session_ref="ses_gone", fork_session=True)
    assert _turn(copy, "hello") == "1:hello"


def test_going_back_to_the_default_model_keeps_the_session(opened: Open) -> None:
    rt = opened(model="fake/two")
    assert _turn(rt, "MODEL") == "fake/two"
    rt.switch(permission_mode="read-only", model=None)
    assert _turn(rt, "MODEL") == "fake/one"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_its_folder_is_the_owners_alone(opened: Open, tmp_path: Path) -> None:
    opened()
    assert (tmp_path / "state" / "chat1" / "opencode").stat().st_mode & 0o077 == 0


def test_stop_from_another_thread_ends_a_running_turn(opened: Open) -> None:
    rt = opened()
    errors: list[TurnError] = []
    thread = threading.Thread(target=lambda: errors.append(_fails(rt, "SILENT")), daemon=True)
    thread.start()
    time.sleep(0.5)
    rt.stop()
    thread.join(15)
    assert [e.kind for e in errors] == ["crashed"] and rt.alive is False
