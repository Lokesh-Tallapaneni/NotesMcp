"""ChildProcess: line reading with an idle timeout, and killing the whole process tree."""

from __future__ import annotations

import contextlib
import json
import sys
import threading
import time

from notesmcp.agent_sessions.process import ChildExitedError, ChildProcess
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
    "import json, os, time\n"
    "print(json.dumps(dict(os.environ)), flush=True)\n"
    "time.sleep(30)\n"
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
