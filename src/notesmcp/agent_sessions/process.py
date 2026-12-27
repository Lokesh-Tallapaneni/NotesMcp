"""A child process read line by line from threads, so it works under any event loop.

``--web`` on Windows runs a Selector loop, where asyncio subprocesses are not supported, so the
agent runtimes use ``subprocess.Popen`` and two reader threads, as ``desktop/caddy.py`` does.
Killing always takes the whole tree: the agent CLIs start MCP servers and tools as children.
A child given a ``record`` file notes its pid there while it runs, so a server that died hard
reaps it on its next start (:func:`reap_recorded`).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Final

import psutil

logger = logging.getLogger(__name__)

_STDERR_KEPT: Final[int] = 50
_EOF: Final = object()
_QUERY_LIMITED_INFORMATION: Final = 0x1000
_STILL_ACTIVE: Final = 259
# Every setting this server reads from its environment has this prefix: the master key, source
# tokens, the database address. An agent that can run a command must not be able to print them.
_SERVER_ONLY_PREFIX: Final = "NOTESMCP_"
# The file in a conversation's state folder naming its running process.
PROCESS_RECORD: Final = "process.json"


def agent_environment(
    extra: Mapping[str, str] | None = None, *, without: Collection[str] = ()
) -> dict[str, str]:
    """This process's environment without the server's own settings, plus ``extra``.

    Everything else passes: the provider CLIs read many variables of their own (API keys, cloud
    routes, proxies, CA bundles), and the person's own variables are theirs to give. ``without``
    names the ones a runtime leaves out because they would change what its program may do.
    """
    kept = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(_SERVER_ONLY_PREFIX) and k not in without
    }
    return {**kept, **(extra or {})}


class ChildExitedError(Exception):
    """The process closed its output; ``stderr_tail`` holds its last error lines."""

    def __init__(self, returncode: int | None, stderr_tail: str) -> None:
        self.returncode = returncode
        self.stderr_tail = stderr_tail
        super().__init__(f"process exited ({returncode}): {stderr_tail[-300:]}")


class ChildProcess:
    """One child: write lines to its stdin, read lines from its stdout with a timeout."""

    def __init__(self, *, record: Path | None = None) -> None:
        self._record = record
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
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        extra_env: Mapping[str, str] | None = None,
        without_env: Collection[str] = (),
    ) -> None:
        """Start ``argv`` in its own process group, in :func:`agent_environment` with
        ``extra_env`` and without ``without_env``; raises ``OSError`` if it cannot run."""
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
            env=agent_environment(extra_env, without=without_env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **kwargs,  # type: ignore[call-overload]
        )
        self._write_record(self._proc.pid)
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
            raise ChildExitedError(self._exit_code(), self.stderr_tail())
        assert isinstance(item, str)
        return item

    def _exit_code(self) -> int | None:
        """The return code of a child that closed its output; None while it is still exiting
        (shutting its own MCP children down), which is no reason to fail differently."""
        proc = self._proc
        if proc is None:
            return None
        try:
            return proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return None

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

    def _write_record(self, pid: int) -> None:
        if self._record is None:
            return
        try:
            created = psutil.Process(pid).create_time()
            self._record.parent.mkdir(parents=True, exist_ok=True)
            self._record.write_text(json.dumps({"pid": pid, "created": created}), encoding="utf-8")
        except (OSError, psutil.Error):
            logger.warning("agent_process_record_failed", extra={"pid": pid}, exc_info=True)

    def _drop_record(self) -> None:
        if self._record is not None:
            with contextlib.suppress(FileNotFoundError):
                self._record.unlink()

    def kill_tree(self) -> None:
        """Kill the process and everything it started; safe to call twice."""
        proc = self._proc
        if proc is None:
            return
        # Read first: a descendant that called setsid has left the process group killpg reaches.
        descendants = _descendants(proc.pid) if proc.poll() is None else []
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
        _kill_all(descendants)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        self.close_stdin()
        self._drop_record()

    @staticmethod
    def _kill_group_leftovers(pid: int) -> None:
        """Children of a leader that already exited still share its process group on POSIX."""
        if sys.platform == "win32":
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGKILL)


def _descendants(pid: int) -> list[psutil.Process]:
    try:
        return list(psutil.Process(pid).children(recursive=True))
    except psutil.Error:
        return []


def _kill_all(processes: Sequence[psutil.Process]) -> None:
    for process in processes:
        with contextlib.suppress(psutil.Error):
            process.kill()


def reap_recorded(root: Path) -> int:
    """Kill each process a ``record`` file under ``root`` names, with its descendants; how many.

    A record is left only by a server that ended without stopping its agents. One whose pid now
    names a process started at another time (the pid was reused) is dropped and nothing is killed.
    """
    reaped = 0
    for record in root.rglob(PROCESS_RECORD):
        try:
            saved = json.loads(record.read_text(encoding="utf-8"))
            process = psutil.Process(int(saved["pid"]))
            if abs(process.create_time() - float(saved["created"])) < 1.0:
                tree = [*_descendants(process.pid), process]
                _kill_all(tree)
                psutil.wait_procs(tree, timeout=10)
                reaped += 1
                logger.info(
                    "agent_process_reaped", extra={"pid": process.pid, "record": str(record)}
                )
        except (OSError, ValueError, KeyError, TypeError, psutil.Error):
            logger.debug(
                "agent_process_record_skipped", extra={"record": str(record)}, exc_info=True
            )
        with contextlib.suppress(FileNotFoundError):
            record.unlink()
    return reaped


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


__all__ = [
    "PROCESS_RECORD",
    "ChildExitedError",
    "ChildProcess",
    "agent_environment",
    "pid_alive",
    "reap_recorded",
]
