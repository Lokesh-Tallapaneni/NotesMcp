"""The runtimes NotesMCP can keep running, by the name stored in ``managed_agents.runtime``."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from typing import Final

from notesmcp.agent_sessions.runtime import Runtime, RuntimeConfig
from notesmcp.agent_sessions.runtimes.acp import HERMES, find_program, hermes_runtime
from notesmcp.agent_sessions.runtimes.claude import ClaudeRuntime
from notesmcp.agent_sessions.runtimes.codex import CodexRuntime

RUNTIMES: Final[dict[str, Callable[[RuntimeConfig], Runtime]]] = {
    "claude": ClaudeRuntime,
    "codex": CodexRuntime,
    "hermes": hermes_runtime,
}

RUNTIME_LABELS: Final[dict[str, str]] = {
    "claude": "Claude Code",
    "codex": "Codex",
    "hermes": "Hermes Agent",
}

_PROGRAMS: Final[dict[str, str]] = {"claude": "claude", "codex": "codex"}


def find_runtime_program(runtime: str) -> str | None:
    """Where the program behind ``runtime`` is on this computer, or None when it is missing."""
    if runtime == "hermes":
        found = find_program(HERMES)
        return found[0] if found else None
    program = _PROGRAMS.get(runtime)
    return shutil.which(program) if program else None


def missing_text(runtime: str) -> str:
    """The sentence for a runtime whose program is not installed."""
    label = RUNTIME_LABELS.get(runtime, runtime)
    program = _PROGRAMS.get(runtime, "hermes")
    return f"{label} ({program}) is not installed on this computer"


__all__ = ["RUNTIMES", "RUNTIME_LABELS", "find_runtime_program", "missing_text"]
