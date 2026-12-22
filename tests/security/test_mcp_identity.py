"""Over MCP HTTP each key is its own agent: whoami names the calling key, not a shared local one."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from veloce import LiveServer
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.mcp_surface import http_mcp_options
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.uvicorn_server import serving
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
    app.mount_mcp(
        transport="http", path="/mcp", **http_mcp_options(Settings(), app.state.mcp_sessions)
    )
    async with LiveServer(app) as server:
        yield server, svc


def _rpc_body(text: str) -> dict[str, Any]:
    """The JSON-RPC message from a plain JSON or a single-event stream response."""
    if text.lstrip().startswith("{"):
        return dict(json.loads(text))
    line = next(line for line in text.splitlines() if line.startswith("data:"))
    return dict(json.loads(line[len("data:") :]))


async def _open_session(server: LiveServer, headers: dict[str, str]) -> dict[str, str]:
    """``initialize`` as an MCP client does; the headers to send on every later call."""
    hello = {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }
    response = await server.post("/mcp", json=hello, headers={**_ACCEPT, **headers})
    assert response.status_code == 200, response.text
    return {**_ACCEPT, **headers, "Mcp-Session-Id": response.headers["mcp-session-id"]}


async def _call_tool(
    server: LiveServer, session: dict[str, str], name: str, **arguments: Any
) -> dict[str, Any]:
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    response = await server.post("/mcp", json=call, headers=session)
    assert response.status_code == 200, response.text
    result = _rpc_body(response.text)["result"]
    assert not result.get("isError"), result
    structured = result.get("structuredContent")
    return dict(structured) if structured is not None else json.loads(result["content"][0]["text"])


async def _whoami(server: LiveServer, headers: dict[str, str]) -> dict[str, Any]:
    return await _call_tool(server, await _open_session(server, headers), "get_current_agent")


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
    one = await _open_session(server, {})
    two = await _open_session(server, {})
    first = await _call_tool(server, one, "get_current_agent")
    second = await _call_tool(server, two, "get_current_agent")
    again = await _call_tool(server, one, "get_current_agent")
    assert first["prefix"] != second["prefix"] and first["prefix"] == again["prefix"]


@pytest.mark.usefixtures("agents_talk_without_approval")
async def test_a_keyless_session_cannot_read_another_sessions_messages(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    one = await _open_session(server, {})
    two = await _open_session(server, {})
    await _call_tool(server, one, "register_agent", display_name="one")
    target = (await _call_tool(server, one, "get_current_agent"))["prefix"]
    sender = await ak.mint(svc.cache, label="sender", scope="write", kind="agent")
    keyed = await _open_session(server, {"X-NotesMCP-API-Key": sender.token})
    await _call_tool(server, keyed, "send_message", to_prefix=target, body="for one only")
    theirs = await _call_tool(server, two, "receive_messages")
    mine = await _call_tool(server, one, "receive_messages")
    assert [m["body"] for m in theirs["messages"]] == []
    assert [m["body"] for m in mine["messages"]] == ["for one only"]


async def test_a_call_without_its_session_is_refused(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    response = await server.post("/mcp", json=call, headers=_ACCEPT)
    assert response.status_code == 400


async def test_a_keyless_mcp_write_is_held_by_agent_rules(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    item = await svc.add_item(title="keep", is_task=True)
    await svc.cache.agents.set_agent_rule("hold_deletes", True)
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "update_item", "arguments": {"item_id": str(item.id), "archived": True}},
    }
    response = await server.post("/mcp", json=call, headers=await _open_session(server, {}))
    result = _rpc_body(response.text)["result"]
    assert result.get("isError") is True, result
    assert "held_by_rule" in json.dumps(result)
    assert not (await svc.get_item(item.id)).item.archived


async def test_a_keyless_api_caller_on_this_computer_is_still_the_owner(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    response = await server.get(
        "/api/v1/messages/peers/me", headers={"X-Requested-With": "NotesMCP"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == "person"


async def test_a_made_up_session_id_is_refused(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    # The identity is derived from the session id, so an id the server never issued must not work.
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {**_ACCEPT, "Mcp-Session-Id": "made-up-session"}
    response = await live[0].post("/mcp", json=call, headers=headers)
    assert response.status_code in {400, 404}, response.text


async def test_open_dev_mode_still_gives_each_keyless_session_its_own_identity(
    live: tuple[LiveServer, AggregatorService], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Off this computer with no keys and NOTESMCP_ALLOW_UNAUTHENTICATED_API=1, two MCP sessions
    # were both "anonymous", which reads the owner's own inbox.
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    monkeypatch.setenv("NOTESMCP_ALLOW_UNAUTHENTICATED_API", "1")
    server, _ = live
    one = await _call_tool(server, await _open_session(server, {}), "get_current_agent")
    two = await _call_tool(server, await _open_session(server, {}), "get_current_agent")
    assert one["prefix"].startswith("mcp-") and two["prefix"].startswith("mcp-")
    assert one["prefix"] != two["prefix"]


async def _push_channel_close_code(authority: str, session: str) -> int | None:
    """The close code the agents push channel answers a keyless ``session`` with, or None."""
    url = f"ws://{authority}/api/v1/messages/ws"
    async with connect(url, additional_headers={"Mcp-Session-Id": session}) as ws:
        try:
            await asyncio.wait_for(ws.recv(), 3)
        except ConnectionClosed:
            return ws.close_code
        except TimeoutError:
            return None
    return None


async def _issued_session(authority: str) -> str:
    hello = {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
    }
    async with httpx.AsyncClient(base_url=f"http://{authority}") as client:
        response = await client.post("/mcp", json=hello, headers=_ACCEPT)
    assert response.status_code == 200, response.text
    return response.headers["mcp-session-id"]


@pytest.fixture
async def on_uvicorn() -> AsyncIterator[str]:
    svc = await _build_aggregator()
    app = create_app(service=svc)
    app.mount_mcp(
        transport="http", path="/mcp", **http_mcp_options(Settings(), app.state.mcp_sessions)
    )
    async with serving(app) as authority:
        yield authority


async def test_the_push_channel_refuses_a_session_id_the_server_never_issued(
    on_uvicorn: str,
) -> None:
    # The keyless identity comes from the session id; a forged one must not open that inbox.
    assert await _push_channel_close_code(on_uvicorn, "made-up-session") == 4001


async def test_the_push_channel_opens_for_a_live_session(on_uvicorn: str) -> None:
    session = await _issued_session(on_uvicorn)
    assert await _push_channel_close_code(on_uvicorn, session) is None


async def test_a_keyless_identity_is_too_long_to_guess(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    # A visible prefix of 8 hex digits could be matched by hashing made-up ids offline.
    me = await _whoami(live[0], {})
    assert len(me["prefix"].removeprefix("mcp-")) >= 32
