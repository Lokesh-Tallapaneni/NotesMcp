"""Smoke test: agent_context operation is auto-discovered and callable."""

from __future__ import annotations

from notesmcp.registry import all_operations
from notesmcp.registry.discovery import discover_all


def test_agent_context_registered() -> None:
    discover_all()
    by_name = {e.name: e for e in all_operations()}
    entry = by_name["agent_context"]
    assert callable(entry.handler)
    assert entry.requires_aggregator is True
