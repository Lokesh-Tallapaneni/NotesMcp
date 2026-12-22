"""Hermes Agent over the Agent Client Protocol (``hermes acp``)."""

from __future__ import annotations

from notesmcp.agent_sessions.runtime import RuntimeConfig
from notesmcp.agent_sessions.runtimes._acp import AcpRuntime
from notesmcp.agent_sessions.runtimes.hermes.spec import SPEC


class HermesRuntime(AcpRuntime):
    """One Hermes session; see ``_acp.AcpRuntime``."""

    def __init__(self, config: RuntimeConfig) -> None:
        super().__init__(config, SPEC)


__all__ = ["HermesRuntime"]
