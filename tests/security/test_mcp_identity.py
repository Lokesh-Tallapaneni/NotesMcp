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
        "params": {"name": "agent_whoami", "arguments": {}},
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


async def test_a_keyless_local_caller_keeps_the_shared_local_identity(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    assert (await _whoami(server, {}))["prefix"] == "__local__"
