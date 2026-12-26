"""The OpenCode runtime's manifest. Imports nothing heavier than the runtime contract."""

from __future__ import annotations

from notesmcp.agent_sessions.runtime import (
    ProgramSearch,
    RuntimeCapability,
    RuntimeFactory,
    RuntimeSpec,
)


def load_opencode() -> RuntimeFactory:
    from notesmcp.agent_sessions.runtimes.opencode.runtime import OpenCodeRuntime

    return OpenCodeRuntime


SPEC = RuntimeSpec(
    order=40,
    name="opencode",
    label="OpenCode",
    program_name="opencode",
    program=ProgramSearch(commands=(("opencode", ()),)),
    load=load_opencode,
    capabilities=frozenset(
        {
            RuntimeCapability.INTERRUPT,
            RuntimeCapability.SWITCH,
            RuntimeCapability.ASK,
            RuntimeCapability.FORK,
        }
    ),
    # Every tool call is put to this server before it runs, and ``start`` refuses an OpenCode
    # that would not (see isolation.py).
    asks_before_commands=True,
)

__all__ = ["SPEC"]
