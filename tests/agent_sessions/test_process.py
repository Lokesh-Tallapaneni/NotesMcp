"""ChildProcess: line reading with an idle timeout, and killing the whole process tree."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time

import psutil
import pytest

from notesmcp.agent_sessions.process import ChildExitedError, ChildProcess, reap_recorded
from tests.agent_sessions.conftest import pid_alive

_SPAWNER = (
    "import subprocess, sys, time\n"
    "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3600)'])\n"
    "print(c.pid, flush=True)\n"
    "time.sleep(3600)\n"
)


def test_read_line_returns_lines_then_none_when_idle(tmp_path) -> None:
    child = ChildProcess()
    child.start([sys.executable, "-c", "print('one', flush=True); import time; time.sleep(30)"],
                cwd=tmp_path)  # fmt: skip
    try:
        assert child.read_line(timeout=10) == "one"
        started = time.monotonic()
        assert child.read_line(timeout=0.5) is None
        assert time.monotonic() - started < 5
    finally:
        child.kill_tree()


def test_a_child_that_closed_its_output_but_still_runs_has_exited_for_the_reader(tmp_path) -> None:
    """A child shutting its MCP children down keeps running after closing stdout; waiting 5 s
    for it raised TimeoutExpired, which no runtime expects, and failed the whole agent (S8-03)."""
    # On Windows a virtual environment's python.exe is a launcher that holds the output open too.
    python = getattr(sys, "_base_executable", sys.executable)
    child = ChildProcess()
    child.start([python, "-c", "import os, time; os.close(1); time.sleep(30)"],
                cwd=tmp_path)  # fmt: skip
    try:
        with pytest.raises(ChildExitedError) as caught:
            child.read_line(timeout=10)
        assert caught.value.returncode is None
    finally:
        child.kill_tree()


def test_read_line_raises_when_the_process_ends(tmp_path) -> None:
    child = ChildProcess()
    child.start([sys.executable, "-c", "import sys; sys.stderr.write('boom\\n'); sys.exit(2)"],
                cwd=tmp_path)  # fmt: skip
    try:
        child.read_line(timeout=10)
    except ChildExitedError as e:
        assert e.returncode == 2
        assert "boom" in e.stderr_tail
    else:
        raise AssertionError("expected ChildExitedError")
    assert child.alive is False


def test_non_utf8_output_is_replaced_not_fatal(tmp_path) -> None:
    child = ChildProcess()
    child.start([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff ok\\n')"],
                cwd=tmp_path)  # fmt: skip
    try:
        line = child.read_line(timeout=10)
        assert line is not None and line.endswith("ok")
    finally:
        child.kill_tree()


def test_kill_tree_kills_grandchild(tmp_path) -> None:
    child = ChildProcess()
    child.start([sys.executable, "-c", _SPAWNER], cwd=tmp_path)
    grandchild = int(child.read_line(timeout=20) or "0")
    assert pid_alive(grandchild)
    child.kill_tree()
    deadline = time.monotonic() + 10
    while pid_alive(grandchild) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not pid_alive(grandchild)
    assert child.alive is False


def test_closing_input_does_not_wait_behind_a_stuck_write(tmp_path) -> None:
    child = ChildProcess()
    # A child that never reads: a large write fills the pipe and blocks.
    child.start([sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path)

    def write() -> None:
        with contextlib.suppress(ChildExitedError):
            child.write_line("x" * 4_000_000)

    writer = threading.Thread(target=write, daemon=True)
    writer.start()
    time.sleep(0.5)
    closing = threading.Thread(target=child.close_stdin, daemon=True)
    try:
        closing.start()
        closing.join(3)
        assert not closing.is_alive(), "closing the input waited behind the stuck write"
    finally:
        child.kill_tree()
        writer.join(10)


_PRINT_ENV = (
    "import json, os, time\nprint(json.dumps(dict(os.environ)), flush=True)\ntime.sleep(30)\n"
)


def test_an_agent_never_sees_the_servers_own_settings(tmp_path, monkeypatch) -> None:
    # Any agent that runs a command could print these: the master key decrypts every credential.
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "secret-master")
    monkeypatch.setenv("notesmcp_github_token", "secret-token")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.example")
    child = ChildProcess()
    child.start([sys.executable, "-c", _PRINT_ENV], cwd=tmp_path,
                extra_env={"NOTESMCP_AGENT_TOKEN": "its-own-key"})  # fmt: skip
    try:
        line = child.read_line(timeout=20)
    finally:
        child.kill_tree()
    assert line is not None
    seen = json.loads(line)
    assert not {k for k in seen if k.upper() in {"NOTESMCP_MASTER_KEY", "NOTESMCP_GITHUB_TOKEN"}}
    assert seen["ANTHROPIC_BASE_URL"] == "https://proxy.example"
    assert seen["NOTESMCP_AGENT_TOKEN"] == "its-own-key"


_LEAVER = (
    "import subprocess, sys, time\n"
    "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3600)'],"
    " start_new_session=True)\n"
    "print(c.pid, flush=True)\n"
    "time.sleep(3600)\n"
)


def _gone(pid: int) -> bool:
    deadline = time.monotonic() + 10
    while pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    return not pid_alive(pid)


@pytest.mark.skipif(sys.platform == "win32", reason="setsid is POSIX; Windows kills by tree")
def test_kill_tree_kills_a_descendant_that_left_the_process_group(tmp_path) -> None:
    child = ChildProcess()
    child.start([sys.executable, "-c", _LEAVER], cwd=tmp_path)
    leaver = int(child.read_line(timeout=20) or "0")
    assert pid_alive(leaver)
    try:
        child.kill_tree()
        assert _gone(leaver)
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(leaver, 9)


def test_a_running_child_is_recorded_and_the_record_goes_when_it_is_killed(tmp_path) -> None:
    record = tmp_path / "state" / "process.json"
    child = ChildProcess(record=record)
    child.start([sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path)
    saved = json.loads(record.read_text(encoding="utf-8"))
    assert saved["pid"] == child.pid and saved["created"] > 0
    child.kill_tree()
    assert not record.exists()


def test_a_process_left_by_an_earlier_server_is_reaped_on_start(tmp_path) -> None:
    left = subprocess.Popen([sys.executable, "-c", _SPAWNER], stdout=subprocess.PIPE)
    try:
        assert left.stdout is not None
        grandchild = int(left.stdout.readline())
        record = tmp_path / "agent" / "chat" / "process.json"
        record.parent.mkdir(parents=True)
        created = psutil.Process(left.pid).create_time()
        record.write_text(json.dumps({"pid": left.pid, "created": created}), encoding="utf-8")
        assert reap_recorded(tmp_path) == 1
        assert _gone(left.pid) and _gone(grandchild) and not record.exists()
    finally:
        left.kill()
        left.wait(timeout=10)


def test_a_record_whose_pid_now_names_another_process_is_dropped_not_killed(tmp_path) -> None:
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        record = tmp_path / "agent" / "chat" / "process.json"
        record.parent.mkdir(parents=True)
        # The recorded process started at another time: the pid was reused.
        record.write_text(json.dumps({"pid": other.pid, "created": 1.0}), encoding="utf-8")
        assert reap_recorded(tmp_path) == 0
        assert pid_alive(other.pid) and not record.exists()
    finally:
        other.kill()
        other.wait(timeout=10)
