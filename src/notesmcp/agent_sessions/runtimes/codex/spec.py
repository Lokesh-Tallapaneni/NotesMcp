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
    # Codex runs with approvalPolicy "never" (see runtime.py): it executes commands without
    # asking this server, so read-only and edit limit only its file writes, not what it runs.
    # This keeps adding a Codex agent local-only, the same as Hermes.
    asks_before_commands=False,
)

__all__ = ["SPEC"]
