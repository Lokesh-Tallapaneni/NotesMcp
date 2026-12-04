"""An MCP tool needs the same key scope as its REST route."""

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


def _result_of(text: str) -> dict[str, Any]:
    """The tool result from a plain JSON reply or from the data lines of an event stream."""
    candidates = [text] + [
        line[len("data:") :] for line in text.splitlines() if line.startswith("data:")
    ]
    for candidate in candidates:
        try:
            message = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(message, dict) and "result" in message:
            return dict(message["result"])
    raise AssertionError(f"no tool result in the reply: {text[:300]!r}")


async def _call(server: LiveServer, token: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }
    r = await server.post("/mcp", json=body, headers={**_ACCEPT, "X-NotesMCP-API-Key": token})
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return _result_of(r.text)


@pytest.mark.parametrize("scope", ["read", "write"])
async def test_sync_over_mcp_refuses_keys_below_admin(
    live: tuple[LiveServer, AggregatorService], scope: str
) -> None:
    server, svc = live
    key = await ak.mint(svc.cache, label=f"{scope}-key", scope=scope)
    result = await _call(server, key.token, "sync", {})
    assert result.get("isError") is True, result
    assert "admin" in json.dumps(result)


async def test_sync_over_mcp_runs_for_an_admin_key(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    key = await ak.mint(svc.cache, label="admin-key", scope="admin")
    result = await _call(server, key.token, "sync", {})
    assert not result.get("isError")


async def test_a_named_source_sync_over_mcp_also_needs_admin(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    key = await ak.mint(svc.cache, label="write-key", scope="write")
    result = await _call(server, key.token, "sync", {"source": "local"})
    assert result.get("isError") is True, result


def test_no_mcp_tool_declares_route_dependencies() -> None:
    """A route with dependencies loses the calling key over MCP; a tool checks in its body."""
    import asyncio

    app = create_app(service=asyncio.run(_build_aggregator()))
    offenders = [
        f"{method} {path}"
        for method, path, info in app.iter_routes(include_hidden=True)
        if info.expose_as_mcp_tool and info.dependencies
    ]
    assert offenders == []


async def _history_ops(server: LiveServer, item_id: str) -> list[str]:
    body = (await server.get(f"/api/v1/items/{item_id}/history")).json()
    return [str(c["op"]) for c in body.get("history", body.get("changes", []))]


async def _new_item(server: LiveServer) -> str:
    r = await server.post(
        "/api/v1/items",
        json={"title": "refusal target", "is_task": True},
        headers={"X-Requested-With": "NotesMCP"},
    )
    return str(r.json()["id"])


async def test_a_refused_mcp_write_is_logged_once(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    item = await _new_item(server)
    key = await ak.mint(svc.cache, label="reader", scope="read")
    result = await _call(server, key.token, "update_item", {"item_id": item, "done": True})
    assert result.get("isError") is True
    assert (await _history_ops(server, item)).count("refused:update_item:write") == 1


async def test_a_refused_http_write_is_logged_once(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    item = await _new_item(server)
    key = await ak.mint(svc.cache, label="reader", scope="read")
    r = await server.request(
        "PATCH",
        f"/api/v1/items/{item}",
        json={"done": True},
        headers={"X-NotesMCP-API-Key": key.token, "X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 403
    assert (await _history_ops(server, item)).count("refused:update_item:write") == 1


async def test_a_write_key_leaves_no_refusal_entry(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    item = await _new_item(server)
    key = await ak.mint(svc.cache, label="writer", scope="write")
    result = await _call(server, key.token, "update_item", {"item_id": item, "done": True})
    assert not result.get("isError")
    assert not [op for op in await _history_ops(server, item) if op.startswith("refused:")]


@pytest.mark.parametrize("fields", [{"done": True}, {"snoozed_until": "2099-01-01"}], ids=str)
async def test_a_refused_update_item_state_edit_is_logged_once(
    live: tuple[LiveServer, AggregatorService], fields: dict[str, Any]
) -> None:
    server, svc = live
    item = await _new_item(server)
    key = await ak.mint(svc.cache, label="reader", scope="read")
    result = await _call(server, key.token, "update_item", {"item_id": item, **fields})
    assert result.get("isError") is True
    refusals = [op for op in await _history_ops(server, item) if op.startswith("refused:")]
    assert len(refusals) == 1, refusals


async def test_the_all_agents_message_view_needs_admin_over_mcp(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    write = await ak.mint(svc.cache, label="writer", scope="write")
    refused = await _call(server, write.token, "agent_list_messages", {})
    assert refused.get("isError") is True, refused
    assert "admin" in json.dumps(refused)
    admin = await ak.mint(svc.cache, label="admin-key", scope="admin")
    allowed = await _call(server, admin.token, "agent_list_messages", {})
    assert not allowed.get("isError"), allowed


async def test_a_source_health_ping_needs_admin_but_summary_and_status_do_not(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    key = await ak.mint(svc.cache, label="reader", scope="read")
    headers = {"X-NotesMCP-API-Key": key.token}
    health = await server.get("/api/v1/sources?detail=health&name=local", headers=headers)
    assert health.status_code == 403, health.text
    assert (await server.get("/api/v1/sources", headers=headers)).status_code == 200
    status = await server.get("/api/v1/sources?detail=status&name=local", headers=headers)
    assert status.status_code == 200, status.text
    over_mcp = await _call(server, key.token, "sources", {"detail": "health", "name": "local"})
    assert over_mcp.get("isError") is True
