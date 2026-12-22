"""The Hermes Agent runtime's manifest (an ACP agent). Imports nothing heavier than the contract."""

from __future__ import annotations

import os
from pathlib import Path

from notesmcp.agent_sessions.runtime import (
    ProgramSearch,
    RuntimeCapability,
    RuntimeFactory,
    RuntimeSpec,
)


def _hermes_dirs() -> tuple[Path, ...]:
    home = Path.home()
    local = os.environ.get("LOCALAPPDATA")
    dirs = [home / ".local" / "bin", home / ".hermes" / "bin"]
    if local:
        dirs.insert(0, Path(local) / "hermes" / "bin")
    return tuple(dirs)


def load_hermes() -> RuntimeFactory:
    from notesmcp.agent_sessions.runtimes.hermes.runtime import HermesRuntime

    return HermesRuntime


SPEC = RuntimeSpec(
    order=30,
    name="hermes",
    label="Hermes Agent",
    program_name="hermes",
    program=ProgramSearch(
        commands=(("hermes-acp", ()), ("hermes", ("acp",))), extra_dirs=_hermes_dirs()
    ),
    load=load_hermes,
    capabilities=frozenset(
        {RuntimeCapability.INTERRUPT, RuntimeCapability.SWITCH, RuntimeCapability.ASK}
    ),
    # Hermes asks over ACP before file edits only; execute_code and terminal never ask.
    asks_before_commands=False,
)

__all__ = ["SPEC"]
