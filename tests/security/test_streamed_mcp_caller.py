"""An MCP call answered as a stream still runs as the key that made it.

Asking for progress (``_meta.progressToken``) makes Veloce answer over SSE. Veloce 0.24 starts the
tool inside the route, while the API-key gate's block still holds the caller; before, it started
once the body streamed and ran as the server itself. Driven through ASGI, as uvicorn serves
``notesmcp --web``, and through Veloce's native transport.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.security.test_mcp_tool_scopes import _ACCEPT, _result_of, live  # noqa: F401
from tests.web.conftest import _build_aggregator


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NOTESMCP_TRUST_PROXY_HEADERS", "NOTESMCP_ALLOWED_HOSTS", "NOTESMCP_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
async def asgi() -> AsyncIterator[tuple[httpx.AsyncClient, AggregatorService]]:
    svc = await _build_aggregator()
    app = create_app(service=svc)
    app.mount_mcp(transport="http", path="/mcp")
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 5555))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        yield client, svc
    await svc.cache.close()


async def _streamed_call(
    client: httpx.AsyncClient, token: str, tool: str, args: dict[str, Any]
) -> dict[str, Any]:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args, "_meta": {"progressToken": "p1"}},
    }
    r = await client.post("/mcp", json=body, headers={**_ACCEPT, "X-NotesMCP-API-Key": token})
    assert r.status_code == 200, r.text[:200]
    return _result_of(r.text)


async def test_a_read_key_cannot_write_by_asking_for_progress(
    asgi: tuple[httpx.AsyncClient, AggregatorService],
) -> None:
    client, svc = asgi
    key = await ak.mint(svc.cache, label="reader", scope="read")
    result = await _streamed_call(
        client, key.token, "create_item", {"title": "x", "tags": ["sneaky"]}
    )
    assert result.get("isError") is True
    assert "insufficient_scope" in str(result)
    assert [t.name for t in await svc.list_tags()] == []


async def test_a_streamed_write_is_recorded_as_the_calling_key(
    asgi: tuple[httpx.AsyncClient, AggregatorService],
) -> None:
    client, svc = asgi
    key = await ak.mint(svc.cache, label="streaming agent", scope="write")
    made = await _streamed_call(client, key.token, "create_item", {"title": "from a stream"})
    assert not made.get("isError"), made
    item_id = made["structuredContent"]["id"]
    history = await client.get(
        f"/api/v1/changes?item_id={item_id}", headers={"X-NotesMCP-API-Key": key.token}
    )
    assert [c["actor"] for c in history.json()["items"]] == ["streaming agent"]


async def _native_streamed_call(
    server: LiveServer, token: str, tool: str, args: dict[str, Any]
) -> dict[str, Any]:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args, "_meta": {"progressToken": "p1"}},
    }
    r = await server.post("/mcp", json=body, headers={**_ACCEPT, "X-NotesMCP-API-Key": token})
    assert r.status_code == 200, r.text[:200]
    return _result_of(r.text)


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("create_item", {"title": "x", "tags": ["sneaky"]}),
        ("sync_sources", {}),
        ("create_link", {"from_item_id": "a", "to_item_id": "b", "link_type": "related"}),
    ],
)
async def test_a_read_key_cannot_write_by_asking_for_progress_on_the_native_transport(
    live: tuple[LiveServer, AggregatorService],  # noqa: F811
    tool: str,
    args: dict[str, Any],
) -> None:
    server, svc = live
    key = await ak.mint(svc.cache, label="reader", scope="read")
    result = await _native_streamed_call(server, key.token, tool, args)
    assert result.get("isError") is True, result
    assert "insufficient_scope" in str(result)
    assert [t.name for t in await svc.list_tags()] == []


async def test_a_streamed_write_on_the_native_transport_is_recorded_as_the_calling_key(
    live: tuple[LiveServer, AggregatorService],  # noqa: F811
) -> None:
    server, svc = live
    key = await ak.mint(svc.cache, label="native agent", scope="write")
    made = await _native_streamed_call(server, key.token, "create_item", {"title": "streamed"})
    assert not made.get("isError"), made
    history = await svc.cache.list_changes(item_id=made["structuredContent"]["id"])
    assert [str(c["actor_label"]) for c in history] == ["native agent"]
