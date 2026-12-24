"""Real-socket coverage for /api/v1/messages/ws trust decisions.

Companion to ``test_agents_ws.py``, which runs through the in-process
``testclient`` shim. ``LiveServer`` binds 127.0.0.1, so a non-loopback caller
is simulated the way a same-box reverse proxy presents one: loopback peer,
``NOTESMCP_TRUST_PROXY_HEADERS=1``, real client in the right-most
X-Forwarded-For entry.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import pytest
from veloce import LiveServer
from websockets.asyncio.client import connect

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

pytestmark = pytest.mark.usefixtures("agents_talk_without_approval")

_WS_PATH = "/api/v1/messages/ws"
_REMOTE_XFF = {"X-Forwarded-For": "127.0.0.1, 203.0.113.9"}
_RECV_TIMEOUT = 5.0
_OP_CLOSE = 0x8


@pytest.fixture(autouse=True)
def _clean_gate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_TRUST_PROXY_HEADERS", raising=False)
    monkeypatch.delenv("NOTESMCP_ALLOW_UNAUTHENTICATED_API", raising=False)


@pytest.fixture
async def live() -> AsyncIterator[tuple[LiveServer, AggregatorService]]:
    svc = await _build_aggregator()
    async with LiveServer(create_app(service=svc)) as server:
        yield server, svc


@pytest.fixture
def trust_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_TRUST_PROXY_HEADERS", "1")


def _ws_url(server: LiveServer) -> str:
    return f"ws://{server.authority}{_WS_PATH}"


async def _server_close_frame(
    server: LiveServer, query: str = "", headers: dict[str, str] | None = None
) -> tuple[int, str]:
    """Upgrade over a raw socket and return the server's first close frame.

    Read off the wire rather than via a client library: Veloce 0.21 keeps the
    TCP connection open for ``CLOSE_HANDSHAKE_TIMEOUT`` after a server-initiated
    close, and ``websockets`` only surfaces the close code once TCP drops.
    """
    reader, writer = await asyncio.open_connection(server.host, server.port)
    try:
        lines = [
            f"GET {_WS_PATH}{query} HTTP/1.1",
            f"Host: {server.authority}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version: 13",
            *(f"{name}: {value}" for name, value in (headers or {}).items()),
        ]
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), _RECV_TIMEOUT)
        assert head.startswith(b"HTTP/1.1 101 "), head
        try:
            first, length = await asyncio.wait_for(reader.readexactly(2), _RECV_TIMEOUT)
        except TimeoutError:
            pytest.fail("no close frame: the server kept the upgraded socket open")
        assert first & 0x0F == _OP_CLOSE, f"expected a close frame, got opcode {first & 0x0F}"
        payload = await reader.readexactly(length & 0x7F)
        return int.from_bytes(payload[:2], "big"), payload[2:].decode("utf-8")
    finally:
        writer.close()
        await writer.wait_closed()


async def _send_to(server: LiveServer, *, sender_token: str, to_prefix: str) -> None:
    r = await server.post(
        "/api/v1/messages",
        json={"to_prefix": to_prefix, "body": "ping"},
        headers={"Authorization": f"Bearer {sender_token}"},
    )
    assert r.status_code == 201, r.text


async def test_bad_token_closes_4001(live: tuple[LiveServer, AggregatorService]) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    assert await _server_close_frame(server, "?token=nmcp_bogus.token") == (
        4001,
        "invalid_api_key",
    )


@pytest.mark.usefixtures("trust_proxy")
async def test_remote_without_keys_closes_4003(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    assert await _server_close_frame(server, headers=_REMOTE_XFF) == (4003, "no_api_keys")


@pytest.mark.usefixtures("trust_proxy")
async def test_remote_without_token_closes_4001_when_keys_exist(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    assert await _server_close_frame(server, headers=_REMOTE_XFF) == (4001, "missing_api_key")


@pytest.mark.usefixtures("trust_proxy")
async def test_remote_with_valid_token_receives_frames(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    me = await ak.mint(svc.cache, label="me")
    other = await ak.mint(svc.cache, label="other")
    for minted in (me, other):
        r = await server.post(
            "/api/v1/messages/peers/me",
            json={"display_name": minted.label},
            headers={"Authorization": f"Bearer {minted.token}"},
        )
        assert r.status_code == 200, r.text

    headers = {**_REMOTE_XFF, "Authorization": f"Bearer {me.token}"}
    async with connect(_ws_url(server), additional_headers=headers) as ws:
        await _send_to(server, sender_token=other.token, to_prefix=me.prefix)
        frame = json.loads(await asyncio.wait_for(ws.recv(), _RECV_TIMEOUT))
        assert frame["from_prefix"] == other.prefix


async def test_forwarded_socket_without_trust_setting_is_closed_4001(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    assert await _server_close_frame(server, headers=_REMOTE_XFF) == (4001, "missing_api_key")


@pytest.mark.parametrize("headers", [{}], ids=["plain"])
async def test_loopback_without_token_is_local_identity(
    live: tuple[LiveServer, AggregatorService], headers: dict[str, str]
) -> None:
    """A direct loopback socket without a token gets the local identity."""
    server, svc = live
    other = await ak.mint(svc.cache, label="other")
    assert (
        await server.post("/api/v1/messages/peers/me", json={"display_name": "Local"})
    ).status_code == 200
    r = await server.post(
        "/api/v1/messages/peers/me",
        json={"display_name": "Other"},
        headers={"Authorization": f"Bearer {other.token}"},
    )
    assert r.status_code == 200, r.text

    async with connect(_ws_url(server), additional_headers=headers) as ws:
        await _send_to(server, sender_token=other.token, to_prefix="__local__")
        frame = json.loads(await asyncio.wait_for(ws.recv(), _RECV_TIMEOUT))
        assert frame["from_prefix"] == other.prefix


async def test_a_web_page_on_another_site_cannot_open_the_keyless_socket(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    refused = (4403, "browser_request_refused")
    assert await _server_close_frame(server, headers={"Origin": "http://evil.example"}) == refused
    assert await _server_close_frame(server, headers={"Sec-Fetch-Site": "cross-site"}) == refused


async def test_the_servers_own_page_can_open_the_keyless_socket(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    own = {"Origin": f"http://{server.authority}"}
    async with connect(_ws_url(server), additional_headers=own) as ws:
        await ws.ping()


async def test_a_local_client_with_no_browser_headers_still_connects(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    async with connect(_ws_url(server)) as ws:
        await ws.ping()


async def test_requiring_auth_closes_the_keyless_socket_even_on_loopback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A setting the server starts with, so it is set before the app is built.
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    svc = await _build_aggregator()
    await ak.mint(svc.cache, label="exists")
    async with LiveServer(create_app(service=svc)) as server:
        assert await _server_close_frame(server) == (4001, "missing_api_key")
