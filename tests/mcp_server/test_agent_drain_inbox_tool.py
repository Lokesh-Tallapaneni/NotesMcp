"""MCP wire-level tests for the agent_drain_inbox tool.

Regression tests the case where an MCP caller omits ``max_messages`` and the
handler receives ``None`` (Veloce does not propagate ``Body(500, embed=True)``
into the tool schema). Pre-fix: the handler crashed at
``min(max_messages, 500)`` and the tool returned 500. Post-fix: the None is
coerced to the intended default (500).
"""

from __future__ import annotations

import pytest

from tests.mcp_server._helpers import make_server, make_service, mcp_call

pytestmark = pytest.mark.asyncio


async def test_drain_inbox_no_args_returns_empty() -> None:
    """Regression: ``agent_drain_inbox()`` (no max_messages) must not 500."""
    svc = await make_service()
    server = await make_server(svc)
    payload = await mcp_call(server, "agent_drain_inbox")
    assert payload == {"messages": [], "truncated": False}


async def test_drain_inbox_explicit_max_messages_returns_empty() -> None:
    """Sanity: explicit ``max_messages`` still works after the None-tolerance fix."""
    svc = await make_service()
    server = await make_server(svc)
    payload = await mcp_call(server, "agent_drain_inbox", max_messages=10)
    assert payload == {"messages": [], "truncated": False}
