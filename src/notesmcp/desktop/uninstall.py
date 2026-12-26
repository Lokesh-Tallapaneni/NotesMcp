"""Uninstall from Settings: delete NotesMCP's own files (when asked), then the program itself.

Only files NotesMCP made are deleted, never a whole folder of the person's: ``NOTESMCP_SQLITE_PATH``
and ``NOTESMCP_ATTACHMENTS_PATH`` may point into folders that hold other files. A folder is
removed only once it is empty; the one exception is Caddy's own folders under the homes
NotesMCP gives it.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

from notesmcp.config import Settings
from notesmcp.credentials.master_key import default_config_dir
from notesmcp.desktop import autostart
from notesmcp.desktop.caddy import CADDY_LOG, CADDYFILE, caddy_dir
from notesmcp.desktop.instance import LOCK_FILE, LOG_FILES, RUNTIME_FILE
from notesmcp.storage.sqlite.driver import BACKGROUND_LOCK_SUFFIX

logger = logging.getLogger(__name__)


# Caddy keeps everything under the XDG homes NotesMCP gives it, in a folder of its own name.
_CADDY_TREES: Final = ("data/caddy", "config/caddy")
_AGENT_FILES: Final = ("claude-mcp.json", "codex-ws-token")
# An agent's own OpenCode: its settings, sessions and logs.
_AGENT_TREE: Final = "opencode"
# NotesMCP's ids, which name attachments and each agent's folder.
_ID: Final = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")


def owned_paths(settings: Settings) -> list[Path]:
    """Every file NotesMCP made for this data folder and config folder, and Caddy's own folders.

    Folders are listed by their files, so a folder that also holds someone else's files keeps
    them: a custom ``NOTESMCP_SQLITE_PATH`` or attachments folder may be a shared one.
    """
    db = settings.sqlite_path
    data = db.parent
    config = default_config_dir()
    caddy = caddy_dir(data)
    agents = settings.agent_state_root
    paths = [db, Path(f"{db}-wal"), Path(f"{db}-shm"), Path(f"{db}{BACKGROUND_LOCK_SUFFIX}")]
    paths += data.glob(f"{db.name}.pre-migrate-*.bak")
    paths += [data / RUNTIME_FILE, data / LOCK_FILE, *(data / "logs" / n for n in LOG_FILES)]
    paths += [caddy / CADDYFILE, caddy / CADDY_LOG, *(caddy / tree for tree in _CADDY_TREES)]
    paths += [
        p for name in _AGENT_FILES for p in (*agents.glob(f"*/{name}"), *agents.glob(f"*/*/{name}"))
    ]
    # Whole folders, so only an agent's own: beside a shared database, "agents" may be anyone's.
    paths += [
        tree
        for tree in agents.glob(f"*/*/{_AGENT_TREE}")
        if _ID.fullmatch(tree.parent.parent.name) and (tree / "data" / "opencode").is_dir()
    ]
    if settings.attachments_path is not None and settings.attachments_path.is_dir():
        paths += [p for p in settings.attachments_path.iterdir() if _ID.fullmatch(p.name)]
    paths += [config / "config.toml", config / "master.key"]
    return paths


def cleaned_folders(settings: Settings) -> list[Path]:
    """The folders NotesMCP's files are deleted from, for the person to see before agreeing."""
    folders = [settings.sqlite_path.parent, default_config_dir()]
    attachments = settings.attachments_path
    if attachments is not None and attachments.parent != settings.sqlite_path.parent:
        folders.append(attachments)
    return list(dict.fromkeys(folders))


def _folders_to_tidy(settings: Settings) -> list[Path]:
    """Folders NotesMCP may have made, deepest first; each goes only once it is empty."""
    data = settings.sqlite_path.parent
    caddy = caddy_dir(data)
    agents = settings.agent_state_root
    folders = [*agents.glob("*/*"), *agents.glob("*"), agents, data / "logs"]
    folders += [caddy / "data", caddy / "config", caddy]
    if settings.attachments_path is not None:
        folders.append(settings.attachments_path)
    folders += cleaned_folders(settings)
    return sorted(dict.fromkeys(folders), key=lambda p: len(p.parts), reverse=True)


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
    paths = owned_paths(settings)
    for path in paths:
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("uninstall: could not delete %s: %s", path, exc)
            left.append(path)
    for folder in _folders_to_tidy(settings):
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


__all__ = ["cleaned_folders", "delete_data", "owned_paths", "start_system_uninstaller"]
