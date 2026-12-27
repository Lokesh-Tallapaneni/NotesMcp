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
import stat
import subprocess
import sys
from pathlib import Path
from typing import Final

from notesmcp.config import Settings
from notesmcp.credentials.master_key import default_config_dir
from notesmcp.desktop import autostart
from notesmcp.desktop.caddy import CADDY_LOG, CADDYFILE, caddy_dir
from notesmcp.desktop.instance import LOCK_FILE, LOG_FILES, RUNTIME_FILE
from notesmcp.storage.agent_ids import OWNER_FILE, database_mark, read_agent_ids, read_claim
from notesmcp.storage.sqlite.driver import BACKGROUND_LOCK_SUFFIX

logger = logging.getLogger(__name__)


# Caddy keeps everything under the XDG homes NotesMCP gives it, in a folder of its own name.
_CADDY_TREES: Final = ("data/caddy", "config/caddy")
_AGENT_FILES: Final = ("claude-mcp.json", "codex-ws-token")
# An agent's own OpenCode: its settings, sessions and logs.
_AGENT_TREE: Final = "opencode"
# Beside the database, named after it: the agents whose folders an uninstall set out to delete.
# The database is gone by the time a second attempt looks for what the first could not delete.
_UNFINISHED: Final = ".uninstall-agents"
_ID: Final = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")


def owned_paths(settings: Settings) -> list[Path]:
    """Every file NotesMCP made for this data folder and config folder, and Caddy's own folders;
    the agents' OpenCode folders are :func:`_agent_trees`.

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
        p
        for name in _AGENT_FILES
        for p in (*agents.glob(f"*/{name}"), *agents.glob(f"*/*/{name}"))
        if not _behind_a_link(p, agents)
    ]
    mine = database_mark(settings.database())
    paths += [
        p
        for p in agents.glob(f"*/{OWNER_FILE}")
        if read_claim(p.parent) == mine and not _behind_a_link(p, agents)
    ]
    if settings.attachments_path is not None and settings.attachments_path.is_dir():
        paths += [p for p in settings.attachments_path.iterdir() if _ID.fullmatch(p.name)]
    paths += [config / "config.toml", config / "master.key"]
    return paths


def _is_link(path: Path) -> bool:
    """A symbolic link, or a Windows junction (which ``islink`` does not count as one)."""
    try:
        found = path.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(found.st_mode):
        return True
    return sys.platform == "win32" and found.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def _behind_a_link(path: Path, root: Path) -> bool:
    """Whether ``root`` or a folder between it and ``path`` is a link, so ``path`` is really
    elsewhere: NotesMCP makes no links there, and what one leads to is not its own to delete."""
    return any(_is_link(p) for p in path.parents if p.is_relative_to(root))


def _unfinished(settings: Settings) -> Path | None:
    """The note's path; None with Postgres, which outlives the uninstall and answers again. A note
    there would belong to an installation that keeps its SQLite file in the same folder."""
    db = settings.database().path
    return None if db is None else db.with_name(db.name + _UNFINISHED)


def _noted(settings: Settings) -> frozenset[str] | None:
    """The agents an earlier attempt set out to delete, or None when none is noted."""
    note = _unfinished(settings)
    try:
        return frozenset(note.read_text(encoding="utf-8").split()) or None if note else None
    except (OSError, UnicodeDecodeError):
        return None


def _agent_trees(settings: Settings) -> tuple[list[Path], list[Path]]:
    """The OpenCode folders of this installation's agents, and those nobody can vouch for.

    They are deleted whole, so where they are is not enough: another installation with its database
    in the same folder keeps its agents there too, "agents" may be another program's, and a link
    leads somewhere else entirely. An agent that another database's server ran last is that one's:
    a copied database has the same agents. An earlier attempt's note counts only once the database
    is gone; one that is there but cannot be read may be another put in its place. With nothing to
    say whose they are, every folder that looks like one is unknown.
    """
    trees = [
        tree
        for tree in settings.agent_state_root.glob(f"*/*/{_AGENT_TREE}")
        if _ID.fullmatch(tree.parent.parent.name)
    ]
    root = settings.agent_state_root
    kept = [t for t in trees if _behind_a_link(t, root)]
    trees = [t for t in trees if t not in kept]
    if not trees:
        return [], kept
    database, noted = settings.database(), _noted(settings)
    known = read_agent_ids(database)
    if known is None and database.path is not None and not database.path.exists():
        known = noted
    if known is None:
        return [], trees + kept
    # What an earlier attempt could not delete, though another database is in its place now.
    kept += [t for t in trees if _agent(t) in (noted or frozenset()) - known]
    mark = database_mark(database)
    mine = [t for t in trees if _agent(t) in known]
    others = [t for t in mine if read_claim(t.parent.parent) not in (None, mark)]
    return [t for t in mine if t not in others], others + kept


def _agent(tree: Path) -> str:
    return tree.parent.parent.name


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
    made = [*agents.glob("*/*"), *agents.glob("*")]
    folders = [p for p in made if not _is_link(p) and not _behind_a_link(p, agents)]
    folders += [data / "logs"] if _is_link(agents) else [agents, data / "logs"]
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


def _delete(paths: list[Path], left: list[Path]) -> None:
    """Delete each path, adding what stays to ``left``."""
    for path in paths:
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("uninstall: could not delete %s: %s", path, exc)
            left.append(path)


def _names_the_database(config: Path) -> bool:
    try:
        text = config.read_text(encoding="utf-8")
        return "sqlite_path" in text or "database_url" in text
    except (OSError, UnicodeDecodeError):
        return False


def delete_data(settings: Settings) -> list[Path]:
    """Delete NotesMCP's files, then its folders if nothing else is in them; what stayed.

    It carries on past a file it cannot delete, so the uninstall itself always goes ahead.
    """
    _release_log_file(settings.sqlite_path.parent / "logs")
    # Read before the database goes, and noted for a second attempt after it has.
    trees, unknown = _agent_trees(settings)
    left: list[Path] = list(unknown)
    for tree in unknown:
        logger.warning("uninstall: left %s: not known to be this installation's", tree)
    note = _unfinished(settings)
    noted = True
    earlier = _noted(settings) or frozenset()
    still_noted = [t for t in unknown if _agent(t) in earlier]
    if trees and note is not None:
        try:
            note.write_text(
                "\n".join({_agent(t) for t in [*trees, *still_noted]}), encoding="utf-8"
            )
        except OSError as exc:
            logger.warning("uninstall: could not note whose folders these are: %s", exc)
            noted = False
    _delete(trees, left)
    owned = owned_paths(settings)
    if not noted and any(tree.exists() for tree in trees):
        # Then only the database can tell a second attempt that what is left is ours.
        db = str(settings.sqlite_path)
        kept = [p for p in owned if str(p) in {db, f"{db}-wal", f"{db}-shm"} and p.exists()]
        left += kept
        owned = [p for p in owned if p not in kept]
    config = default_config_dir() / "config.toml"
    if any(tree.exists() for tree in trees) and _names_the_database(config):
        # A second attempt finds the folders beside the database this file names.
        left.append(config)
        owned.remove(config)
    _delete(owned, left)
    if note is not None and not any(tree.exists() for tree in [*trees, *still_noted]):
        try:
            note.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("uninstall: could not delete %s: %s", note, exc)
            left.append(note)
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
