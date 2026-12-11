"""The runtimes NotesMCP can keep running, by the name stored in ``managed_agents.runtime``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from notesmcp.agent_sessions.runtime import Runtime, RuntimeConfig
from notesmcp.agent_sessions.runtimes.claude import ClaudeRuntime

RUNTIMES: Final[dict[str, Callable[[RuntimeConfig], Runtime]]] = {
    "claude": ClaudeRuntime,
}

__all__ = ["RUNTIMES"]
