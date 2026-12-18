"""An exclusive lock on a file, held by one process at a time and dropped by the OS if it dies."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import IO, Self


def _try_lock(handle: IO[bytes]) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(handle: IO[bytes]) -> None:
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class FileLock:
    """Held until :meth:`release` or the end of the process; never blocks to take."""

    def __init__(self, path: Path, handle: IO[bytes]) -> None:
        self.path = path
        self._handle = handle

    @classmethod
    def acquire(cls, path: Path) -> Self | None:
        """The lock on ``path``, or None while another process holds it."""
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a+b")
        if not _try_lock(handle):
            handle.close()
            return None
        return cls(path, handle)

    @property
    def held(self) -> bool:
        return not self._handle.closed

    def release(self) -> None:
        if not self.held:
            return
        _unlock(self._handle)
        self._handle.close()


__all__ = ["FileLock"]
