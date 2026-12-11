"""``notesmcp agent channel``: the Claude Code channel server against a real local server."""

from __future__ import annotations

import asyncio
import json
import queue
from collections.abc import AsyncIterator
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.agent_sessions.channel import ChannelServer, serve_channel
from notesmcp.agent_sessions.listen import KEY_REFUSED_EXIT, InboxWatcher
from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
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


class Session:
    """Claude Code's side of the stdio pipe."""

    def __init__(self) -> None:
        self.stdin: queue.Queue[str] = queue.Queue()
        self.out: list[dict[str, Any]] = []

    def write(self, text: str) -> None:
        self.out.append(json.loads(text))

    def request(self, request_id: int, method: str, params: dict[str, Any] | None = None) -> None:
        message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}
        self.stdin.put(json.dumps(message) + "\n")

    def notify(self, method: str) -> None:
        self.stdin.put(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")

    def answer(self, request_id: int) -> dict[str, Any] | None:
        return next((m for m in self.out if m.get("id") == request_id), None)

    def channel_events(self) -> list[dict[str, Any]]:
        return [m for m in self.out if m.get("method") == "notifications/claude/channel"]


@pytest.fixture
async def session(live: LiveServer, svc: AggregatorService) -> AsyncIterator[tuple[Session, Any]]:
    me = await agent_key(svc, "Channel")
    s = Session()
    async with InboxWatcher(live.base_url, me.token, say=lambda _: None) as watcher:
        server = ChannelServer(watcher, read_line=s.stdin.get, write=s.write)
        task = asyncio.create_task(server.run())
        try:
            yield s, me
        finally:
            s.stdin.put("")
            assert await asyncio.wait_for(task, 10) == 0


async def _initialized(s: Session) -> dict[str, Any]:
    s.request(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    answer = await until(lambda: s.answer(1))
    s.notify("notifications/initialized")
    return dict(answer)


async def test_initialize_advertises_the_channel(session: tuple[Session, Any]) -> None:
    s, _ = session
    answer = await _initialized(s)
    result = answer["result"]
    assert result["capabilities"]["experimental"] == {"claude/channel": {}}
    assert "tools" in result["capabilities"]
    assert "reply tool" in result["instructions"]
    s.request(2, "tools/list")
    tools = (await until(lambda: s.answer(2)))["result"]["tools"]
    assert [t["name"] for t in tools] == ["reply"]


async def test_a_send_becomes_one_channel_event(
    session: tuple[Session, Any], live: LiveServer
) -> None:
    s, me = session
    await _initialized(s)
    sent = await send_as_local(live.base_url, me.prefix, "status?")
    events = await until(s.channel_events)
    await asyncio.sleep(0.5)
    assert len(s.channel_events()) == 1
    params = events[0]["params"]
    assert params["content"] == "Message from __local__ (__local__):\nstatus?"
    assert params["meta"] == {"from": "__local__", "from_name": "__local__", "message_id": sent}


async def test_reply_sends_and_acks(
    session: tuple[Session, Any], live: LiveServer, svc: AggregatorService
) -> None:
    s, me = session
    await _initialized(s)
    sent = await send_as_local(live.base_url, me.prefix, "status?")
    await until(s.channel_events)
    s.request(
        3, "tools/call", {"name": "reply", "arguments": {"message_id": sent, "text": "all good"}}
    )
    answer = await until(lambda: s.answer(3))
    assert answer["result"] == {"content": [{"type": "text", "text": "Sent to __local__."}]}
    wake = WakeRegistry()
    assert await messaging.recv(svc.cache, wake, recipient_prefix=me.prefix) == []
    back = await messaging.recv(svc.cache, wake, recipient_prefix="__local__")
    assert [(m.body, m.reply_to) for m in back] == [("all good", sent)]


async def test_reply_to_an_unknown_message_is_a_tool_error(session: tuple[Session, Any]) -> None:
    s, _ = session
    await _initialized(s)
    s.request(4, "tools/call", {"name": "reply", "arguments": {"message_id": "x", "text": "hi"}})
    answer = await until(lambda: s.answer(4))
    assert answer["result"]["isError"] is True


async def test_unknown_method_is_an_error(session: tuple[Session, Any]) -> None:
    s, _ = session
    s.request(5, "resources/list")
    answer = await until(lambda: s.answer(5))
    assert answer["error"]["code"] == -32601


async def test_bad_key_exits_2(live: LiveServer) -> None:
    notes: list[str] = []
    code = await serve_channel(
        live.base_url, "nmcp_nope.bad", read_line=lambda: "", write=lambda _: None, say=notes.append
    )
    assert code == KEY_REFUSED_EXIT
    assert "refused this key" in notes[-1]
