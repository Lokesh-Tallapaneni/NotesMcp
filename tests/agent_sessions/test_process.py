"""ChildProcess: line reading with an idle timeout, and killing the whole process tree."""

from __future__ import annotations

import sys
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
                cwd=tmp_path, env=None)  # fmt: skip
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
                cwd=tmp_path, env=None)  # fmt: skip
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
                cwd=tmp_path, env=None)  # fmt: skip
    try:
        line = child.read_line(timeout=10)
        assert line is not None and line.endswith("ok")
    finally:
        child.kill_tree()


def test_kill_tree_kills_grandchild(tmp_path) -> None:
    child = ChildProcess()
    child.start([sys.executable, "-c", _SPAWNER], cwd=tmp_path, env=None)
    grandchild = int(child.read_line(timeout=20) or "0")
    assert pid_alive(grandchild)
    child.kill_tree()
    deadline = time.monotonic() + 10
    while pid_alive(grandchild) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not pid_alive(grandchild)
    assert child.alive is False
