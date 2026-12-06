"""Over MCP HTTP each key is its own agent: whoami names the calling key, not a shared local one."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

_ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NOTESMCP_TRUST_PROXY_HEADERS", "NOTESMCP_ALLOWED_HOSTS", "NOTESMCP_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
async def live() -> AsyncIterator[tuple[LiveServer, AggregatorService]]:
    svc = await _build_aggregator()
    app = create_app(service=svc)
    app.mount_mcp(transport="http", path="/mcp")
    async with LiveServer(app) as server:
        yield server, svc


def _rpc_body(text: str) -> dict[str, Any]:
    """The JSON-RPC message from a plain JSON or a single-event stream response."""
    if text.lstrip().startswith("{"):
        return dict(json.loads(text))
    line = next(line for line in text.splitlines() if line.startswith("data:"))
    return dict(json.loads(line[len("data:") :]))


async def _whoami(server: LiveServer, headers: dict[str, str]) -> dict[str, Any]:
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "get_current_agent", "arguments": {}},
    }
    response = await server.post("/mcp", json=call, headers={**_ACCEPT, **headers})
    assert response.status_code == 200
    result = _rpc_body(response.text)["result"]
    structured = result.get("structuredContent")
    return dict(structured) if structured is not None else json.loads(result["content"][0]["text"])


async def test_two_keys_get_two_identities_over_mcp(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    first = await ak.mint(svc.cache, label="first", scope="write")
    second = await ak.mint(svc.cache, label="second", scope="read")
    one = await _whoami(server, {"X-NotesMCP-API-Key": first.token})
    two = await _whoami(server, {"X-NotesMCP-API-Key": second.token})
    assert one["prefix"] == first.prefix
    assert two["prefix"] == second.prefix
    assert one["prefix"] != two["prefix"]


async def test_a_keyless_mcp_caller_is_a_reviewed_agent_not_the_owner(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    me = await _whoami(server, {})
    assert me["prefix"].startswith("mcp-") and (me["scope"], me["kind"]) == ("write", "agent")


async def test_two_keyless_mcp_sessions_get_two_identities(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    one = await _whoami(server, {"Mcp-Session-Id": "session-one"})
    two = await _whoami(server, {"Mcp-Session-Id": "session-two"})
    again = await _whoami(server, {"Mcp-Session-Id": "session-one"})
    assert one["prefix"] != two["prefix"] and one["prefix"] == again["prefix"]


async def test_a_keyless_mcp_write_is_held_by_agent_rules(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    item = await svc.add_item(title="keep", is_task=True)
    await svc.cache.set_agent_rule("hold_deletes", True)
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "update_item", "arguments": {"item_id": str(item.id), "archived": True}},
    }
    response = await server.post("/mcp", json=call, headers=_ACCEPT)
    result = _rpc_body(response.text)["result"]
    assert result.get("isError") is True, result
    assert "held_by_rule" in json.dumps(result)
    assert not (await svc.get_item(item.id)).item.archived


async def test_a_keyless_api_caller_on_this_computer_is_still_the_owner(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    response = await server.get("/api/v1/agents/whoami", headers={"X-Requested-With": "NotesMCP"})
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == "person"
