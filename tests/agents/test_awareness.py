"""Tests for the agent-awareness layer (Patterns 1 + 2 from the research).

Pattern 1 — every tool description self-introduces the multi-agent surface,
and `agent_register` / `agent_list_agents` responses include peer roster +
protocol hints so the agent learns the API from its own response.

Pattern 2 — `serverInfo.instructions` is emitted on MCP initialize so
clients that honour it (Claude Code, Gemini CLI) auto-inject a protocol
primer into the system prompt.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.agents.mcp_instructions import INSTRUCTIONS, apply
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

# Pattern 1 — tool descriptions ------------------------------------------------


@pytest.mark.parametrize(
    "tool_name,must_contain",
    [
        ("agent_register", "multiple ai agents"),
        ("agent_register", "agent_list_agents"),
        ("agent_send", "another"),
        ("agent_recv", "block"),
        ("agent_ack", "backpressure"),
        ("agent_list_agents", "discover peers"),
        ("agent_list_messages", "history"),
    ],
)
def test_tool_descriptions_are_self_introducing(tool_name: str, must_contain: str) -> None:
    """Every connecting client reads `tools/list`; descriptions must teach the
    multi-agent surface so the agent doesn't need a manually-pasted primer."""
    from notesmcp.registry import _state

    # Re-run discovery so the operations module is fully loaded.
    from notesmcp.registry.discovery import discover_all

    discover_all()
    entry = _state.get_operation(tool_name)
    assert entry is not None, f"operation {tool_name} not registered"
    assert entry.description is not None, f"{tool_name} has no description"
    desc = entry.description.lower()
    assert must_contain.lower() in desc, (
        f"{tool_name} description missing self-introducing phrase "
        f"{must_contain!r}: {entry.description!r}"
    )


def test_register_response_includes_peers_and_welcome_protocol() -> None:
    """First response the agent sees after registering must include a peer
    roster AND a protocol overview so the LLM forms the right mental model
    from its own tool-call output (covers clients that drop `instructions`)."""
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    r = client.post("/api/agents/register", json={"display_name": "Solo"})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    assert "peers" in body
    assert isinstance(body["peers"], list)
    assert "welcome" in body
    welcome = body["welcome"].lower()
    for token in ("agent_send", "agent_recv", "agent_ack", "wait_secs"):
        assert token.lower() in welcome, f"welcome missing {token!r}: {body['welcome']!r}"


def test_list_agents_response_includes_you_field() -> None:
    """`agent_list_agents` returns a `you` field so the agent verifies its
    own identity without an extra round-trip."""
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    client.post("/api/agents/register", json={"display_name": "Solo"})
    r = client.get("/api/agents/list")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["you"] == "__local__"
    assert "peers" in body
    assert "agents" in body


# Pattern 2 — instructions injection ------------------------------------------


def test_apply_patches_initialize_once() -> None:
    """Calling `apply()` twice must not double-wrap. The instructions field
    should appear on the initialize response either way."""
    from veloce.contrib.mcp.server import MCPServer

    apply()
    apply()  # second call must not double-wrap
    # Build a throwaway server and call _initialize directly.
    from veloce import Veloce

    app = Veloce(title="probe")
    server = MCPServer(app)
    result = server._initialize({"protocolVersion": "2025-06-18"})
    assert "instructions" in result
    assert result["instructions"] == INSTRUCTIONS


def test_initialize_through_mcp_endpoint_returns_instructions() -> None:
    """End-to-end: a real /mcp initialize call returns the instructions
    field so the client (Claude Code, Gemini CLI) injects it."""
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    r = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
    )
    assert r.status_code == 200, r.text
    # The streamable-HTTP transport streams back as SSE — walk the frames,
    # concatenate every `data: <line>` (SSE allows a multi-line data field
    # by prefixing each continuation with `data: `), stop at the first blank
    # line that ends the event, then json.loads that.
    raw = r.text
    payload = None
    import json as _json

    for chunk in raw.split("\n\n"):
        data_lines = [
            line[len("data: ") :] for line in chunk.splitlines() if line.startswith("data: ")
        ]
        if not data_lines:
            continue
        try:
            payload = _json.loads("\n".join(data_lines))
        except _json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and "result" in payload:
            break
    assert payload is not None and "result" in payload, f"no MCP result in response: {raw[:200]!r}"
    result = payload["result"]
    assert "instructions" in result, f"no instructions in {result!r}"
    assert "agent_register" in result["instructions"].lower()


def test_instructions_text_mentions_every_tool() -> None:
    """Lint the canned text so a future edit can't silently drop a tool from
    the system-prompt primer."""
    text = INSTRUCTIONS.lower()
    for tool in (
        "agent_register",
        "agent_list_agents",
        "agent_send",
        "agent_recv",
        "agent_ack",
        "agent_list_messages",
    ):
        assert tool in text, f"INSTRUCTIONS does not mention {tool!r}"
