"""What an OpenCode server started by NotesMCP may load and do.

OpenCode merges rules from many places: the person's and the project's config files, custom
agents, plugins, and permissions saved with "always". Any of them can let a command run unasked,
and a policy in an earlier file beats a later one, so none may load. Each conversation therefore
has its own config and data folders, project files are off, and the only settings are
``settings(mode)``. Their ``experimental.tool.auto`` policy makes a tool's requests questions to
this server, whatever a rule or a saved permission says (checked against OpenCode 2.4.5; run
``scripts/opencode_isolation_check.py`` after an update).

The shell tool does not request everything it does: OpenCode leaves a change of folder out of the
commands it asks about, and with it any file that command writes to, so ``cd . > file`` runs
unasked. It is therefore on offer only in full access, where nothing is refused anyway.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any, Final

from notesmcp.agent_sessions.runtime import MCP_SERVER_NAME
from notesmcp.core.secure_file import private_dir

# The tools an agent may call at all. The rest are off: ``execute`` (code that can use the
# network) runs without asking, ``subagent`` always outlives the turn, ``question`` waits for a
# terminal, and a tool a later OpenCode adds is off until it is known here.
_TOOLS: Final = ("read", "glob", "grep", "edit", "external_directory", "webfetch",
                 "websearch", f"{MCP_SERVER_NAME}_*")  # fmt: skip


def _rule(action: str, resource: str, effect: str) -> dict[str, str]:
    return {"action": action, "resource": resource, "effect": effect}


CONFIG: Final[dict[str, Any]] = {
    "permissions": [_rule("*", "*", "deny"), *(_rule(tool, "*", "ask") for tool in _TOOLS)],
    "policies": [
        _rule("experimental.tool.auto", "*", "deny"),
        _rule("experimental.permission.save", "*", "deny"),
        _rule("plugin.use", "*", "deny"),
        _rule("skill.use", "*", "deny"),
        _rule("mcp.use", "*", "deny"),
        _rule("mcp.use", MCP_SERVER_NAME, "allow"),
    ],
    "providers": {},
    # Each of these runs programs or calls a model on its own, outside a turn.
    "automations": False,
    "formatter": False,
    "lsp": False,
    "snapshots": False,
    "warming": False,
    "share": "disabled",
    "update": "disable",
}


def runs_commands(mode: str) -> bool:
    """Whether an agent in ``mode`` is offered the shell tool; fixed while its server runs."""
    return mode == "full"


def settings(mode: str) -> dict[str, Any]:
    """The settings OpenCode starts with for an agent in ``mode``."""
    if not runs_commands(mode):
        return dict(CONFIG)
    return {**CONFIG, "permissions": [*CONFIG["permissions"], _rule("shell", "*", "ask")]}


# The person's own OPENCODE_ settings can name another config, database or server; these two only
# say how to sign in and where Git Bash is.
# A provider key for the server alone: a command the agent runs has no use for it.
KEY_ENV: Final = "OPENCODE_API_KEY"
_KEPT_ENV: Final = frozenset({KEY_ENV, "OPENCODE_GIT_BASH_PATH"})


class Home:
    """One conversation's OpenCode folders, inside its private state folder."""

    def __init__(self, state_dir: Path) -> None:
        state_dir = state_dir.resolve()  # a relative database path makes this one relative too
        self._siblings = state_dir.parent
        self._root = state_dir / "opencode"
        self.config = self._root / "config"
        self.database = self._root / "data" / "opencode" / "opencode.db"
        # Names the session in ``database``, so another conversation can find it to copy.
        self._session = self._root / "session"

    def prepare(self) -> None:
        private_dir(self._root)
        shutil.rmtree(self.config, ignore_errors=True)
        self.config.mkdir()
        self.database.parent.mkdir(parents=True, exist_ok=True)

    def environment(
        self, password: str, providers: Mapping[str, object], mode: str
    ) -> dict[str, str]:
        """``providers`` holds the person's API keys (signin.py): given here, OpenCode keeps them
        in memory, while a sign-in through its API would write them to ``database``."""
        return {
            "OPENCODE_PASSWORD": password,
            "OPENCODE_CONFIG_DIR": str(self.config),
            "OPENCODE_CONFIG_CONTENT": json.dumps(
                {**settings(mode), "providers": {**CONFIG["providers"], **providers}}
            ),
            "OPENCODE_CONFIG_PROJECT_DISABLE": "1",
            "OPENCODE_DISABLE_CLAUDE_CODE": "1",
            # Without a sign-in OpenCode would quietly answer with a free model.
            "OPENCODE_DISABLE_FREE_MODELS": "1",
            "OPENCODE_DB": str(self.database),
            "XDG_DATA_HOME": str(self._root / "data"),
            "XDG_STATE_HOME": str(self._root / "state"),
        }

    def note_session(self, session_id: str) -> None:
        self._session.write_text(session_id, encoding="utf-8")

    def copy_from_owner(self, session_id: str) -> bool:
        """Copy the database of the conversation that owns ``session_id`` here; False when no
        conversation of this agent has it any more."""
        for note in self._siblings.glob("*/opencode/session"):
            if note != self._session and note.read_text(encoding="utf-8") == session_id:
                source = note.parent / "data" / "opencode" / "opencode.db"
                for old in self.database.parent.glob("opencode.db*"):
                    old.unlink()
                # SQLite's own copy: the owner may be writing to it.
                with (
                    closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as theirs,
                    closing(sqlite3.connect(self.database)) as ours,
                ):
                    theirs.backup(ours)
                return True
        return False


def removed_environment() -> list[str]:
    """The person's OpenCode variables that an agent's OpenCode must not see."""
    return [k for k in os.environ if k.upper().startswith("OPENCODE_") and k not in _KEPT_ENV]


def foreign_settings(entries: object, config_dir: Path) -> str | None:
    """What OpenCode loaded besides ``CONFIG`` (an administrator's file, say), or None.

    ``entries`` is its answer to ``GET /api/config``; anything unreadable counts as foreign.
    """
    documents = 0
    for entry in entries if isinstance(entries, list) else [None]:
        if not isinstance(entry, dict):
            return "settings it did not describe"
        path = entry.get("path")
        if entry.get("type") == "document" and path is None:
            documents += 1
        elif entry.get("type") != "directory" or Path(str(path)).resolve() != config_dir.resolve():
            return str(path)
    return None if documents == 1 else "settings from more than one source"


__all__ = [
    "CONFIG",
    "KEY_ENV",
    "Home",
    "foreign_settings",
    "removed_environment",
    "runs_commands",
    "settings",
]
