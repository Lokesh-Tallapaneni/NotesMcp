"""Every change carries the id of the call that made it, on every transport (audit P2-26).

REST keeps the access log's id and each MCP tool call (HTTP or stdio) has its own. A background
sync tick runs outside any request, so before its own id the archive purge and sync it drives
logged none.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.web.app import create_app
from tests.mcp_server._helpers import make_server, make_service, mcp_call
from tests.web.conftest import _build_aggregator

_ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
async def live() -> AsyncIterator[tuple[LiveServer, AggregatorService]]:
    svc = await _build_aggregator()
    app = create_app(service=svc)
    app.mount_mcp(transport="http", path="/mcp")
    async with LiveServer(app) as server:
        yield server, svc


async def _logged_request_id(svc: AggregatorService, item_id: str) -> str | None:
    (change,) = await svc.cache.list_changes(item_id=item_id)
    return change["request_id"]


def _rpc(text: str) -> dict[str, Any]:
    if text.lstrip().startswith("{"):
        return dict(json.loads(text))
    line = next(line for line in text.splitlines() if line.startswith("data:"))
    return dict(json.loads(line[len("data:") :]))


async def test_a_rest_change_logs_the_access_log_id(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    r = await server.post(
        "/api/v1/items", json={"title": "Over REST"}, headers={"X-Request-ID": "rest-7"}
    )
    assert await _logged_request_id(svc, r.json()["id"]) == "rest-7"


async def test_an_mcp_http_change_logs_an_id(live: tuple[LiveServer, AggregatorService]) -> None:
    server, svc = live
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "create_item", "arguments": {"title": "Over MCP"}},
    }
    r = await server.post("/mcp", json=call, headers=_ACCEPT)
    result = _rpc(r.text)["result"]
    created = result.get("structuredContent") or json.loads(result["content"][0]["text"])
    assert await _logged_request_id(svc, created["id"])


async def test_an_mcp_http_change_logs_the_id_of_the_request_that_carried_it(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "create_item", "arguments": {"title": "Carried"}},
    }
    r = await server.post("/mcp", json=call, headers={**_ACCEPT, "X-Request-ID": "mcp-carrier-3"})
    result = _rpc(r.text)["result"]
    created = result.get("structuredContent") or json.loads(result["content"][0]["text"])
    assert await _logged_request_id(svc, created["id"]) == "mcp-carrier-3"


async def test_a_stdio_change_logs_an_id_of_its_own_per_call() -> None:
    svc = await make_service()
    try:
        server = await make_server(svc)
        first = await mcp_call(server, "create_item", title="One")
        second = await mcp_call(server, "create_item", title="Two")
        ids = [await _logged_request_id(svc, c["id"]) for c in (first, second)]
    finally:
        await svc.cache.close()
    assert all(ids) and ids[0] != ids[1]


async def test_a_background_sync_tick_runs_under_an_id_of_its_own() -> None:
    import asyncio

    from notesmcp.aggregator.background_sync import BackgroundSync
    from notesmcp.security.scope import current_request_id

    svc = await make_service()
    ticker = BackgroundSync(service=svc)
    seen: list[str | None] = []

    async def work() -> None:
        seen.append(current_request_id())
        ticker._stopping.set()
        ticker._woken.set()

    def start_tick() -> list[asyncio.Task[None]]:
        # A tick starts its syncs and jobs as tasks and does not wait; they carry its id.
        return [asyncio.create_task(work())]

    ticker._start_tick = start_tick  # type: ignore[method-assign]
    ticker.start()
    assert ticker._task is not None
    await asyncio.wait_for(ticker._task, 5)
    assert len(seen) == 1 and (seen[0] or "").startswith("sync-")
