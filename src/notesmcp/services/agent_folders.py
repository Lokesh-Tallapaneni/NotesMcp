"""The folders on this computer a new agent may work in, one level at a time (names only)."""

from __future__ import annotations

import ctypes
import logging
import os
import stat
import string
import sys
from dataclasses import dataclass
from pathlib import Path

from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.services.agent_sessions import checked_workdir

logger = logging.getLogger(__name__)

MAX_FOLDERS = 500
_NETWORK_REFUSAL = "Network folders cannot be browsed here."
_DRIVE_REMOTE = 4  # GetDriveTypeW: a letter mapped to a share


@dataclass(slots=True, frozen=True)
class Folder:
    """One folder: its name and its full path."""

    name: str
    path: str


@dataclass(slots=True, frozen=True)
class FolderListing:
    """An open folder and the folders in it."""

    path: str
    parent: str | None
    folders: list[Folder]
    # How many folders are in it; past MAX_FOLDERS the rest are not listed (a path can be typed).
    total: int
    # Where browsing can start: the home folder and each drive.
    places: list[Folder]
    # Why an agent may not work in the open folder, or None when it may.
    refusal: str | None


def list_folders(path: str | None, settings: Settings) -> FolderListing:
    """The folders in ``path`` (the home folder when not given). Blocking: run it in a thread."""
    here = _checked_path(path) if path else Path.home().resolve()
    try:
        with os.scandir(here) as entries:
            found = [Folder(e.name, str(here / e.name)) for e in entries if _is_shown(e)]
    except OSError as e:
        logger.info("agent_folder_unreadable", extra={"error": type(e).__name__})
        raise ValidationError(
            field="path", reason=f"NotesMCP cannot open {here} on this computer."
        ) from e
    found.sort(key=lambda f: f.name.casefold())
    return FolderListing(
        path=str(here),
        parent=str(here.parent) if here.parent != here else None,
        folders=found[:MAX_FOLDERS],
        total=len(found),
        places=_places(),
        refusal=_refusal(here, settings),
    )


def _checked_path(path: str) -> Path:
    # Opening \\host\share would sign this computer in to a host the caller names.
    if path.strip().replace("/", "\\").startswith("\\\\"):
        raise ValidationError(field="path", reason=_NETWORK_REFUSAL)
    here = Path(path.strip())
    if not here.is_absolute():
        raise ValidationError(field="path", reason="Give the full path of a folder.")
    if _is_network_drive(here.drive):
        raise ValidationError(field="path", reason=_NETWORK_REFUSAL)
    try:
        # From the root down: looking at what is behind a link would already follow it.
        if any(_may_leave_this_computer(p) for p in (*reversed(here.parents), here)):
            raise ValidationError(field="path", reason="Links to other folders cannot be browsed.")
        return here.resolve()
    except (OSError, RuntimeError, ValueError) as e:  # a link to itself, a NUL in the name
        raise ValidationError(field="path", reason="There is no such folder.") from e


def _is_network_drive(drive: str) -> bool:
    """Whether a drive letter (``Z:``) is mapped to a network share."""
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\") == _DRIVE_REMOTE)


def _may_leave_this_computer(path: str | Path | os.DirEntry[str]) -> bool:
    """A symbolic link on Windows may point at a network host, which following it would sign in to.
    Folders a cloud drive syncs are marked like links but are none, and stay."""
    return sys.platform == "win32" and os.path.islink(path)


def _is_shown(entry: os.DirEntry[str]) -> bool:
    """A folder that is neither hidden nor the system's; one that cannot be read is left out, and
    so is a name with a space at its end: a typed path loses it and would open another folder."""
    if entry.name.startswith((".", "$")) or entry.name != entry.name.strip():
        return False
    try:
        if _may_leave_this_computer(entry) or not entry.is_dir():
            return False
        if sys.platform == "win32":
            marks = entry.stat(follow_symlinks=False).st_file_attributes
            return not marks & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)
    except OSError:
        return False
    return True


def _places() -> list[Folder]:
    home = Folder("Home", str(Path.home().resolve()))
    if sys.platform == "win32":
        drives = [f"{letter}:" for letter in string.ascii_uppercase]
        # Asked first: a share that is gone makes the look for its root wait.
        local = [d for d in drives if not _is_network_drive(d) and os.path.exists(f"{d}\\")]
        return [home, *(Folder(d, f"{d}\\") for d in local)]
    return [home, Folder("/", "/")]


def _refusal(here: Path, settings: Settings) -> str | None:
    try:
        checked_workdir(str(here), settings)
    except ValidationError as e:
        return e.reason
    return None


__all__ = ["MAX_FOLDERS", "Folder", "FolderListing", "list_folders"]
