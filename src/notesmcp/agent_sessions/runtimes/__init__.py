"""The runtimes NotesMCP can keep running, by the name stored in ``managed_agents.runtime``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from notesmcp.agent_sessions.runtime import Runtime, RuntimeConfig
from notesmcp.agent_sessions.runtimes.acp import hermes_runtime
from notesmcp.agent_sessions.runtimes.claude import ClaudeRuntime
from notesmcp.agent_sessions.runtimes.codex import CodexRuntime

RUNTIMES: Final[dict[str, Callable[[RuntimeConfig], Runtime]]] = {
    "claude": ClaudeRuntime,
    "codex": CodexRuntime,
    "hermes": hermes_runtime,
}

__all__ = ["RUNTIMES"]
