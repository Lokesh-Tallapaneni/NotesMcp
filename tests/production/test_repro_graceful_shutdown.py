"""Reproduction for production-deployment-plan P20: a restart must not wait on open streams."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest
import uvicorn

from notesmcp.entrypoint import SHUTDOWN_TIMEOUT_SECS, build_server
from notesmcp.web.app import create_app
from tests._trust import app_with_switches
from tests.web.conftest import _build_aggregator

BUDGET_SECS = 15.0


async def _serve(server: uvicorn.Server) -> tuple[asyncio.Task[None], int]:
    task = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.05)
    assert server.started, "server did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    return task, int(port)


async def _open_clients(port: int) -> tuple[httpx.AsyncClient, list[asyncio.Task[object]]]:
    client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=None)

    async def hold_sse() -> None:
        async with client.stream("GET", "/api/v1/events") as resp:
            async for _ in resp.aiter_bytes():
                pass

    async def hold_long_poll() -> None:
        await client.post(
            "/api/v1/messages/receive",
            json={"wait_secs": 60},
            headers={"X-Requested-With": "NotesMCP"},
        )

    holders = [asyncio.create_task(hold_sse()), asyncio.create_task(hold_long_poll())]
    await asyncio.sleep(0.8)  # let both connections establish
    return client, holders


async def test_p20_restart_with_open_stream_and_waiting_agent_finishes_quickly() -> None:
    svc = await _build_aggregator()
    app = create_app(service=svc)
    server = build_server(app, host="127.0.0.1", port=0, service=svc)
    task, port = await _serve(server)
    client, holders = await _open_clients(port)
    try:
        started = time.monotonic()
        server.should_exit = True
        await asyncio.wait_for(task, timeout=BUDGET_SECS + 5)
        elapsed = time.monotonic() - started
    finally:
        for h in holders:
            h.cancel()
        await asyncio.gather(*holders, return_exceptions=True)
        await client.aclose()
    assert elapsed < BUDGET_SECS, f"shutdown took {elapsed:.1f}s"


async def test_p20_streams_are_closed_by_the_app_before_the_timeout() -> None:
    svc = await _build_aggregator()
    app = create_app(service=svc)
    server = build_server(app, host="127.0.0.1", port=0, service=svc)
    task, port = await _serve(server)
    client, holders = await _open_clients(port)
    try:
        started = time.monotonic()
        server.should_exit = True
        await asyncio.wait_for(task, timeout=BUDGET_SECS + 5)
        elapsed = time.monotonic() - started
        # Closing the streams ourselves finishes well inside the hard timeout.
        assert elapsed < SHUTDOWN_TIMEOUT_SECS
    finally:
        for h in holders:
            h.cancel()
        await asyncio.gather(*holders, return_exceptions=True)
        await client.aclose()


def test_p20_server_config_sets_bounded_timeouts() -> None:
    server = build_server(app_with_switches(), host="127.0.0.1", port=0, service=None)  # type: ignore[arg-type]
    cfg = server.config
    assert cfg.timeout_graceful_shutdown == SHUTDOWN_TIMEOUT_SECS
    assert cfg.timeout_keep_alive > 0
    assert cfg.limit_concurrency and cfg.limit_concurrency > 0
    assert cfg.workers == 1


@pytest.mark.parametrize("secs", [SHUTDOWN_TIMEOUT_SECS])
def test_p20_shutdown_timeout_is_under_the_restart_budget(secs: int) -> None:
    assert secs < BUDGET_SECS
