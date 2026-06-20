"""Agent-facing one-shot briefing operation."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.registry import operation
from notesmcp.serialization import serialize_agent_context


@operation(
    name="agent_context",
    description=(
        "One-shot LLM briefing: overdue, due_today, assigned_to_me, inbox, stale, plus "
        "snoozed_waking_today, recently_done, source health and counts. Deduplicated by item id "
        "(an overdue assigned-to-me item appears only under overdue). Use as the FIRST call when "
        "answering 'what's on my plate' — saves chaining 5+ tools."
    ),
    requires_aggregator=True,
)
async def agent_context(svc: AggregatorService) -> dict[str, Any]:
    """One-shot LLM briefing across overdue / due-today / assigned / inbox / stale."""
    ctx = await svc.agent_context()
    return serialize_agent_context(ctx)
