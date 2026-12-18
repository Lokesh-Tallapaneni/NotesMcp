"""A child process read line by line from threads, so it works under any event loop.

``--web`` on Windows runs a Selector loop, where asyncio subprocesses are not supported, so the
agent runtimes use ``subprocess.Popen`` and two reader threads, as ``desktop/caddy.py`` does.
Killing always takes the whole tree: the agent CLIs start MCP servers and tools as children.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

logger = logging.getLogger(__name__)

_STDERR_KEPT: Final[int] = 50
_EOF: Final = object()
_QUERY_LIMITED_INFORMATION: Final = 0x1000
_STILL_ACTIVE: Final = 259
# Every setting this server reads from its environment has this prefix: the master key, source
# tokens, the database address. An agent that can run a command must not be able to print them.
_SERVER_ONLY_PREFIX: Final = "NOTESMCP_"


def agent_environment(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """This process's environment without the server's own settings, plus ``extra``.

    Everything else passes: the provider CLIs read many variables of their own (API keys, cloud
    routes, proxies, CA bundles), and the person's own variables are theirs to give.
    """
    kept = {k: v for k, v in os.environ.items() if not k.upper().startswith(_SERVER_ONLY_PREFIX)}
    return {**kept, **(extra or {})}


class ChildExitedError(Exception):
    """The process closed its output; ``stderr_tail`` holds its last error lines."""

    def __init__(self, returncode: int | None, stderr_tail: str) -> None:
        self.returncode = returncode
        self.stderr_tail = stderr_tail
        super().__init__(f"process exited ({returncode}): {stderr_tail[-300:]}")


class ChildProcess:
    """One child: write lines to its stdin, read lines from its stdout with a timeout."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[bytes] | None = None
        self._lines: queue.Queue[object] = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=_STDERR_KEPT)
        self._write_lock = threading.Lock()

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(
        self, argv: Sequence[str], *, cwd: Path, extra_env: Mapping[str, str] | None = None
    ) -> None:
        """Start ``argv`` in its own process group, in :func:`agent_environment` with
        ``extra_env``; raises ``OSError`` if it cannot run."""
        kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            )
        else:
            kwargs["start_new_session"] = True
        self._proc = subprocess.Popen(
            list(argv),
            cwd=str(cwd),
            env=agent_environment(extra_env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **kwargs,  # type: ignore[call-overload]
        )
        threading.Thread(target=self._read_stdout, daemon=True, name="agent-stdout").start()
        threading.Thread(target=self._read_stderr, daemon=True, name="agent-stderr").start()

    def _read_stdout(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for raw in self._proc.stdout:
            self._lines.put(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
        self._lines.put(_EOF)

    def _read_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        for raw in self._proc.stderr:
            self._stderr.append(raw.decode("utf-8", errors="replace").rstrip("\r\n"))

    def stderr_tail(self) -> str:
        return "\n".join(self._stderr)

    def write_line(self, text: str) -> None:
        """Send one line; raises ``ChildExitedError`` when the process is gone."""
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise ChildExitedError(None, "not started")
        try:
            with self._write_lock:
                proc.stdin.write(text.encode("utf-8") + b"\n")
                proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            raise ChildExitedError(proc.poll(), self.stderr_tail()) from e

    def read_line(self, *, timeout: float) -> str | None:
        """The next stdout line, ``None`` after ``timeout`` seconds of silence."""
        try:
            item = self._lines.get(timeout=timeout)
        except queue.Empty:
            return None
        if item is _EOF:
            self._lines.put(_EOF)
            proc = self._proc
            returncode = proc.wait(timeout=5) if proc is not None else None
            raise ChildExitedError(returncode, self.stderr_tail())
        assert isinstance(item, str)
        return item

    def close_stdin(self) -> None:
        """Close the child's input; skipped while a write is stuck in it (a child that stopped
        reading), since the close would wait behind that write. Killing the process ends both."""
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdin.closed:
            return
        if not self._write_lock.acquire(blocking=False):
            logger.debug("agent_stdin_busy_on_close")
            return
        try:
            proc.stdin.close()
        except OSError:
            logger.debug("agent_stdin_close_failed", exc_info=True)
        finally:
            self._write_lock.release()

    def wait_exit(self, timeout: float) -> bool:
        """Wait up to ``timeout`` seconds for the process to end by itself."""
        proc = self._proc
        if proc is None:
            return True
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return False
        return True

    def kill_tree(self) -> None:
        """Kill the process and everything it started; safe to call twice."""
        proc = self._proc
        if proc is None:
            return
        if proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                )
            else:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
        else:
            self._kill_group_leftovers(proc.pid)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        self.close_stdin()

    @staticmethod
    def _kill_group_leftovers(pid: int) -> None:
        """Children of a leader that already exited still share its process group on POSIX."""
        if sys.platform == "win32":
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGKILL)


def pid_alive(pid: int) -> bool:
    """Whether a process with ``pid`` is running on this computer."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


__all__ = ["ChildExitedError", "ChildProcess", "pid_alive"]
