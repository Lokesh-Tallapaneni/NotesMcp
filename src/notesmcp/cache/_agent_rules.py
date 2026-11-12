"""Stored on/off switches for what agents may change."""

from __future__ import annotations

from typing import TYPE_CHECKING

import aiosqlite


class AgentRulesMixin:
    """Read and set the agent rules; unset rules fall back to their defaults."""

    if TYPE_CHECKING:

        def _require_conn(self) -> aiosqlite.Connection: ...

    async def get_agent_rules(self) -> dict[str, bool]:
        """Every stored rule as ``{rule: enabled}`` (callers merge in the defaults)."""
        conn = self._require_conn()
        async with conn.execute("SELECT rule, enabled FROM agent_rules") as cur:
            return {str(r["rule"]): bool(r["enabled"]) async for r in cur}

    async def set_agent_rule(self, rule: str, enabled: bool) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO agent_rules (rule, enabled) VALUES (?, ?) "
            "ON CONFLICT(rule) DO UPDATE SET enabled = excluded.enabled",
            (rule, int(enabled)),
        )
