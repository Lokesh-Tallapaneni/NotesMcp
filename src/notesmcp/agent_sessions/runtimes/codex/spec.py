"""The Codex runtime's manifest. Imports nothing heavier than the runtime contract."""

from __future__ import annotations

from notesmcp.agent_sessions.runtime import ProgramSearch, RuntimeFactory, RuntimeSpec


def load_codex() -> RuntimeFactory:
    from notesmcp.agent_sessions.runtimes.codex.runtime import CodexRuntime

    return CodexRuntime


SPEC = RuntimeSpec(
    order=20,
    name="codex",
    label="Codex",
    program_name="codex",
    program=ProgramSearch(commands=(("codex", ()),)),
    load=load_codex,
    # approvalPolicy "never" (see runtime.py): Codex runs commands without asking this server.
    # Its sandbox limits what they may change, not what they may read, so adding a Codex agent
    # stays local-only.
    asks_before_commands=False,
)

__all__ = ["SPEC"]
