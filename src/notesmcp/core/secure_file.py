"""Files that hold a secret (a key, a token, a config with a provider's token): the owner's alone.

POSIX only honours a mode when a file is created, so a secret is written to a fresh temporary file
made with that mode and then moved over the old one: its bytes are never readable by anyone else,
not even for a moment, whatever mode the old file had. Windows ignores the modes.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

PRIVATE_FILE: Final = 0o600
PRIVATE_DIR: Final = 0o700


def write_private(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically, readable and writable by its owner only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.unlink(missing_ok=True)
    # O_EXCL: a fresh file, so the mode applies (umask can only narrow it).
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    os.replace(temp, path)


def private_dir(path: Path) -> Path:
    """Create ``path`` (and missing parents) and make it its owner's alone; returns it."""
    path.mkdir(mode=PRIVATE_DIR, parents=True, exist_ok=True)
    path.chmod(PRIVATE_DIR)
    return path


__all__ = ["PRIVATE_DIR", "PRIVATE_FILE", "private_dir", "write_private"]
