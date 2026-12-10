"""Uninstall from Settings: delete NotesMCP's own files (when asked), then the program itself.

Only files NotesMCP made are deleted, never a whole folder: ``NOTESMCP_SQLITE_PATH`` may point
into a folder that holds other files. A folder is removed only once it is empty.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from notesmcp.config import Settings
from notesmcp.credentials.master_key import default_config_dir
from notesmcp.desktop import autostart
from notesmcp.desktop.caddy import caddy_dir
from notesmcp.desktop.instance import LOCK_FILE, RUNTIME_FILE

logger = logging.getLogger(__name__)


def owned_paths(settings: Settings) -> list[Path]:
    """Every file and folder NotesMCP keeps for this data folder and config folder."""
    db = settings.sqlite_path
    data = db.parent
    config = default_config_dir()
    paths = [db, Path(f"{db}-wal"), Path(f"{db}-shm"), *data.glob(f"{db.name}.pre-migrate-*.bak")]
    paths += [data / "logs", data / RUNTIME_FILE, data / LOCK_FILE, caddy_dir(data)]
    if settings.attachments_path is not None:
        paths.append(settings.attachments_path)
    paths += [config / "config.toml", config / "master.key"]
    return paths


def _release_log_file(logs: Path) -> None:
    """A windowed run writes stderr to ``logs/``; Windows cannot delete a file that is open."""
    stream = sys.stderr
    name = getattr(stream, "name", None)
    if stream is None or not isinstance(name, str) or Path(name).parent != logs:
        return
    quiet = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 - replaces stderr for good
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler) and handler.stream is stream:
            handler.setStream(quiet)
    sys.stderr = sys.stdout = quiet
    stream.close()


def delete_data(settings: Settings) -> list[Path]:
    """Delete NotesMCP's files, then its folders if nothing else is in them; what stayed.

    It carries on past a file it cannot delete, so the uninstall itself always goes ahead.
    """
    _release_log_file(settings.sqlite_path.parent / "logs")
    left: list[Path] = []
    for path in owned_paths(settings):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("uninstall: could not delete %s: %s", path, exc)
            left.append(path)
    for folder in {settings.sqlite_path.parent, default_config_dir()}:
        with contextlib.suppress(OSError):  # not empty (other files live there), or gone
            folder.rmdir()
    return left


def start_system_uninstaller() -> None:
    """Remove the program: Velopack's uninstaller on Windows, the AppImage itself on Linux."""
    autostart.set_autostart(False, command=autostart.launch_command())
    if sys.platform == "win32":
        updater = Path(sys.executable).resolve().parent.parent / "Update.exe"
        if not updater.exists():
            logger.warning("uninstall: no Update.exe beside %s; only the data was removed", updater)
            return
        # Detached, so it outlives this process; it waits for NotesMCP to exit.
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(
            [str(updater), "uninstall", "--silent"], creationflags=flags, close_fds=True
        )
        return
    image = os.environ.get("APPIMAGE")
    if image:
        Path(image).unlink(missing_ok=True)  # a running AppImage keeps working until it exits


__all__ = ["delete_data", "owned_paths", "start_system_uninstaller"]
