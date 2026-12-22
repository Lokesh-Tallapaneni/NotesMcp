"""``notesmcp agent listen`` against a real local server."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import pytest
from veloce import LiveServer

from notesmcp.agent_sessions.listen import (
    KEY_REFUSED_EXIT,
    KeyRefusedError,
    listen,
    refused_text,
)
from notesmcp.aggregator.service import AggregatorService
from notesmcp.web.app import create_app
from tests.agent_sessions._live import agent_key, send_as_local, until
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def svc() -> AsyncIterator[AggregatorService]:
    service = await _build_aggregator()
    yield service
    await service.cache.close()


@pytest.fixture
async def live(svc: AggregatorService) -> AsyncIterator[LiveServer]:
    async with LiveServer(create_app(service=svc)) as server:
        yield server


async def _listening(
    base_url: str, token: str, lines: list[str], notes: list[str]
) -> asyncio.Task[int]:
    task = asyncio.create_task(listen(base_url, token, out=lines.append, say=notes.append))
    await until(lambda: any(n.startswith("listening") for n in notes) or task.done())
    return task


async def _stop(task: asyncio.Task[int]) -> None:
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_prints_a_line_within_2_seconds(live: LiveServer, svc: AggregatorService) -> None:
    me = await agent_key(svc, "Listener")
    lines: list[str] = []
    notes: list[str] = []
    task = await _listening(live.base_url, me.token, lines, notes)
    try:
        sent = await send_as_local(live.base_url, me.prefix, "hello there")
        await until(lambda: lines, timeout=2)
        assert json.loads(lines[0]) == {
            "id": sent,
            "from": "__local__",
            "from_name": "__local__",
            "preview": "hello there",
        }
    finally:
        await _stop(task)


async def test_backlog_and_preview(live: LiveServer, svc: AggregatorService) -> None:
    me = await agent_key(svc, "Listener")
    await send_as_local(live.base_url, me.prefix, "x" * 500)
    lines: list[str] = []
    task = await _listening(live.base_url, me.token, lines, [])
    try:
        await until(lambda: lines)
        assert json.loads(lines[0])["preview"] == "x" * 200
        await asyncio.sleep(0.5)
        assert len(lines) == 1
    finally:
        await _stop(task)


async def test_name_registers_the_key(live: LiveServer, svc: AggregatorService) -> None:
    from notesmcp.security import api_keys as ak

    minted = await ak.mint(svc.cache, label="raw", scope="write", kind="agent")
    notes: list[str] = []
    task = asyncio.create_task(
        listen(live.base_url, minted.token, name="Fresh", out=lambda _: None, say=notes.append)
    )
    try:
        await until(lambda: any(n.startswith("listening") for n in notes))
        agent = await svc.cache.agents.get_agent(minted.prefix)
        assert agent["display_name"] == "Fresh"
        assert not any("not registered" in n for n in notes)
    finally:
        await _stop(task)


async def test_bad_key_exits_2(live: LiveServer) -> None:
    notes: list[str] = []
    code = await listen(live.base_url, "nmcp_nope.bad", out=lambda _: None, say=notes.append)
    assert code == KEY_REFUSED_EXIT
    assert "refused this key" in notes[-1]


async def test_reconnects_after_the_server_restarts(svc: AggregatorService) -> None:
    me = await agent_key(svc, "Listener")
    first = LiveServer(create_app(service=svc))
    await first.__aenter__()
    port = first.port
    lines: list[str] = []
    notes: list[str] = []
    task = await _listening(first.base_url, me.token, lines, notes)
    try:
        await first.__aexit__(None, None, None)
        await until(lambda: any(n.startswith("lost the connection") for n in notes))
        async with LiveServer(create_app(service=svc), port=port) as second:
            await send_as_local(second.base_url, me.prefix, "after restart")
            await until(lambda: lines, timeout=15)
        assert json.loads(lines[0])["preview"] == "after restart"
    finally:
        await _stop(task)


async def test_waits_for_a_server_that_is_not_up_yet(svc: AggregatorService) -> None:
    import socket

    me = await agent_key(svc, "Early")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    lines: list[str] = []
    notes: list[str] = []
    task = asyncio.create_task(
        listen(f"http://127.0.0.1:{port}", me.token, out=lines.append, say=notes.append)
    )
    try:
        await until(lambda: any("cannot reach" in n for n in notes) or task.done())
        assert not task.done()
        async with LiveServer(create_app(service=svc), port=port) as server:
            await send_as_local(server.base_url, me.prefix, "you're early")
            await until(lambda: lines, timeout=15)
        assert json.loads(lines[0])["preview"] == "you're early"
    finally:
        await _stop(task)


def test_a_keyless_refusal_asks_for_a_key_not_a_new_one() -> None:
    text = refused_text(KeyRefusedError("Agents run on this server", keyless=True))
    assert "Pass --key or set NOTESMCP_API_KEY" in text
    assert "refused this key" not in text
