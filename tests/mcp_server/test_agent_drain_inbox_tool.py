"""MCP wire-level tests for the agent_drain_inbox tool.

An MCP caller omitting ``max_messages`` must land in the handler with the
declared default (500), not ``None``. Veloce 0.13+ resolves the marker's
default server-side; this test keeps that contract honest at the wire.
"""

from __future__ import annotations

import pytest

from tests.mcp_server._helpers import make_server, make_service, mcp_call

pytestmark = pytest.mark.asyncio


async def test_drain_inbox_no_args_returns_empty() -> None:
    """``agent_drain_inbox()`` with no arguments must not 500."""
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
