"""One desktop app per user: a lock in the data folder, and a hand-over to the app that holds it.

The running app writes ``runtime.json`` (its port, pid and a per-run token) once it listens. A
second launch asks it, over loopback with that token, to show its window, then exits, so two
processes never write the same database.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Final

import httpx

from notesmcp.core.paths import DESKTOP_PREFIX
from notesmcp.core.secure_file import write_private
from notesmcp.storage.file_lock import FileLock

LOCK_FILE: Final[str] = "notesmcp.lock"
RUNTIME_FILE: Final[str] = "runtime.json"
# What a windowed run writes stderr to under ``<data>/logs``, and its one rotated copy.
LOG_FILES: Final[tuple[str, str]] = ("notesmcp.log", "notesmcp.log.1")
TOKEN_HEADER: Final[str] = "X-NotesMCP-Desktop"
_POLL_SECS: Final[float] = 0.1


class InstanceLock:
    """Held for as long as this desktop app runs; the operating system drops it if the app dies."""

    def __init__(self, folder: Path, lock: FileLock) -> None:
        self._folder = folder
        self._lock = lock

    @classmethod
    def acquire(cls, folder: Path) -> InstanceLock | None:
        """The lock, or None when another NotesMCP app holds it."""
        lock = FileLock.acquire(folder / LOCK_FILE)
        return None if lock is None else cls(folder, lock)

    def write_runtime(self, *, port: int, token: str) -> None:
        """Tell a later launch where this app listens; written once the server accepts calls."""
        # It holds the token that controls the app: owner-only, like master.key.
        write_private(
            self._folder / RUNTIME_FILE,
            json.dumps({"pid": os.getpid(), "port": port, "token": token}),
        )

    def release(self) -> None:
        if not self._lock.held:  # released already (uninstall releases it before deleting data)
            return
        (self._folder / RUNTIME_FILE).unlink(missing_ok=True)
        self._lock.release()


def _is_held(folder: Path) -> bool:
    probe = InstanceLock.acquire(folder)
    if probe is None:
        return True
    probe.release()
    return False


def _read_runtime(folder: Path) -> dict[str, object] | None:
    try:
        found = json.loads((folder / RUNTIME_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def running_port(folder: Path) -> int | None:
    """The port of the app holding the lock, or None when none is running (or still starting)."""
    found = _read_runtime(folder) if _is_held(folder) else None
    port = found.get("port") if found else None
    return port if isinstance(port, int) else None


def _post_to_running(
    found: dict[str, object], action: str, transport: httpx.BaseTransport | None
) -> bool:
    try:
        with httpx.Client(transport=transport, timeout=5.0) as http:
            answer = http.post(
                f"http://127.0.0.1:{found['port']}{DESKTOP_PREFIX}/{action}",
                headers={TOKEN_HEADER: str(found["token"])},
            )
    except httpx.HTTPError:
        return False
    return answer.status_code == 204


def ask_running(
    folder: Path,
    action: str,
    *,
    wait_secs: float = 15.0,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """Ask the running app to ``show`` its window or ``quit``; False when no app runs.

    While the other app is still starting (lock held, no runtime file yet) this waits for it.
    """
    deadline = time.monotonic() + wait_secs
    while time.monotonic() < deadline:
        if not _is_held(folder):
            return False
        found = _read_runtime(folder)
        if found is not None and _post_to_running(found, action, transport):
            return True
        time.sleep(_POLL_SECS)
    return False


def hand_over(
    folder: Path, *, wait_secs: float = 15.0, transport: httpx.BaseTransport | None = None
) -> bool:
    """A second launch: show the running app's window instead of starting another."""
    return ask_running(folder, "show", wait_secs=wait_secs, transport=transport)


__all__ = [
    "LOCK_FILE",
    "LOG_FILES",
    "RUNTIME_FILE",
    "TOKEN_HEADER",
    "InstanceLock",
    "ask_running",
    "hand_over",
    "running_port",
]
