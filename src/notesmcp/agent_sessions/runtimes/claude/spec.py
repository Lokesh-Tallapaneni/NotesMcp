"""The Claude Code runtime's manifest. Imports nothing heavier than the runtime contract."""

from __future__ import annotations

from notesmcp.agent_sessions.runtime import (
    ProgramSearch,
    RuntimeCapability,
    RuntimeFactory,
    RuntimeSpec,
)


def load_claude() -> RuntimeFactory:
    from notesmcp.agent_sessions.runtimes.claude.runtime import ClaudeRuntime

    return ClaudeRuntime


SPEC = RuntimeSpec(
    order=10,
    name="claude",
    label="Claude Code",
    program_name="claude",
    program=ProgramSearch(commands=(("claude", ()),)),
    load=load_claude,
    capabilities=frozenset(
        {
            RuntimeCapability.INTERRUPT,
            RuntimeCapability.SWITCH,
            RuntimeCapability.ASK,
            RuntimeCapability.FORK,
        }
    ),
)

__all__ = ["SPEC"]
