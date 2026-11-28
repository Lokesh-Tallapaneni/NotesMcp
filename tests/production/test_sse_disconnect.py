"""A live-updates stream whose browser left must stop and free its subscriber slot.

uvicorn drops writes to a closed connection without an error, so before the stream asked for the
disconnect, every page load left one subscriber behind: at 200 the server refused new streams
and every change logged a "slow subscriber" warning per ghost.
"""

from __future__ import annotations

import asyncio

import httpx

from notesmcp.entrypoint import build_server
from notesmcp.web.app import create_app
from tests.production.test_repro_graceful_shutdown import _serve
from tests.web.conftest import _build_aggregator


async def _open_and_drop(port: int) -> None:
    async with (
        httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=5) as client,
        client.stream("GET", "/api/v1/events") as resp,
    ):
        async for chunk in resp.aiter_bytes():
            assert b"connected" in chunk
            break


async def test_streams_of_clients_that_left_free_their_subscriber() -> None:
    svc = await _build_aggregator()
    server = build_server(create_app(service=svc), host="127.0.0.1", port=0, service=svc)
    task, port = await _serve(server)
    try:
        for _ in range(3):
            await _open_and_drop(port)
        for _ in range(60):
            if svc.event_subscriber_count() == 0:
                break
            await asyncio.sleep(0.1)
        assert svc.event_subscriber_count() == 0
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=20)
