"""Real-socket coverage for the /api/v1/* + /mcp API-key gate and its CSRF check.

``LiveServer`` serves the app on an ephemeral 127.0.0.1 port, so the gate sees
a genuine socket peer instead of the in-process ``testclient`` shim. Remote
callers are reached through the ``NOTESMCP_TRUST_PROXY_HEADERS`` path: the
peer stays loopback (as behind a same-box reverse proxy) and the right-most
X-Forwarded-For entry names the real client.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

_API_PATH = "/api/v1/sources"
_REGISTER_PATH = "/api/v1/messages/peers/me"
_REMOTE_IP = "203.0.113.9"
# Left-most entry forged by the client, right-most appended by the proxy.
_SPOOFED_XFF = f"127.0.0.1, {_REMOTE_IP}"
_MCP_PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
_MCP_ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(autouse=True)
def _clean_gate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_TRUST_PROXY_HEADERS", raising=False)
    monkeypatch.delenv("NOTESMCP_ALLOW_UNAUTHENTICATED_API", raising=False)


@pytest.fixture
async def live() -> AsyncIterator[tuple[LiveServer, AggregatorService]]:
    svc = await _build_aggregator()
    app = create_app(service=svc)
    app.mount_mcp(transport="http", path="/mcp")
    async with LiveServer(app) as server:
        yield server, svc


@pytest.fixture
def trust_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_TRUST_PROXY_HEADERS", "1")


def _remote(extra: dict[str, str] | None = None) -> dict[str, str]:
    return {"X-Forwarded-For": _SPOOFED_XFF, **(extra or {})}


async def test_loopback_peer_reaches_api_without_token(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    r = await server.get(_API_PATH)
    assert r.status_code == 200


async def test_loopback_peer_reaches_mcp_without_token(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    r = await server.post("/mcp", json=_MCP_PING, headers=_MCP_ACCEPT)
    assert r.status_code == 200
    assert '"result"' in r.text


@pytest.mark.parametrize("path", [_API_PATH, "/mcp"])
@pytest.mark.usefixtures("trust_proxy")
async def test_spoofed_leftmost_xff_does_not_bypass_gate(
    live: tuple[LiveServer, AggregatorService], path: str
) -> None:
    server, _ = live
    r = await server.post(path, json=_MCP_PING, headers=_remote(_MCP_ACCEPT))
    assert r.status_code == 401
    assert r.json()["code"] == "no_api_keys"


@pytest.mark.usefixtures("trust_proxy")
async def test_rightmost_loopback_xff_is_trusted(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    r = await server.get(_API_PATH, headers={"X-Forwarded-For": f"{_REMOTE_IP}, 127.0.0.1"})
    assert r.status_code == 200


async def test_forwarded_request_without_trust_setting_is_remote(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    """A proxy we were not told about must not make a remote caller look local (P1)."""
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    r = await server.get(_API_PATH, headers={"X-Forwarded-For": _REMOTE_IP})
    assert r.status_code == 401
    assert r.json()["code"] == "missing_api_key"


@pytest.mark.usefixtures("trust_proxy")
async def test_remote_without_token_is_missing_api_key(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    r = await server.get(_API_PATH, headers=_remote())
    assert r.status_code == 401
    assert r.json()["code"] == "missing_api_key"


@pytest.mark.parametrize("header", ["Authorization", "X-NotesMCP-API-Key"])
@pytest.mark.usefixtures("trust_proxy")
async def test_remote_with_valid_key_is_allowed(
    live: tuple[LiveServer, AggregatorService], header: str
) -> None:
    server, svc = live
    minted = await ak.mint(svc.cache, label="live")
    token = f"Bearer {minted.token}" if header == "Authorization" else minted.token
    r = await server.get(_API_PATH, headers=_remote({header: token}))
    assert r.status_code == 200


@pytest.mark.usefixtures("trust_proxy")
async def test_remote_with_valid_key_reaches_mcp(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    minted = await ak.mint(svc.cache, label="live-mcp")
    headers = _remote({**_MCP_ACCEPT, "Authorization": f"Bearer {minted.token}"})
    r = await server.post("/mcp", json=_MCP_PING, headers=headers)
    assert r.status_code == 200


@pytest.mark.usefixtures("trust_proxy")
async def test_remote_with_revoked_key_is_rejected(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="still-active")
    minted = await ak.mint(svc.cache, label="to-revoke")
    auth = _remote({"Authorization": f"Bearer {minted.token}"})
    assert (await server.get(_API_PATH, headers=auth)).status_code == 200

    assert await ak.revoke(svc.cache, prefix=minted.prefix)
    r = await server.get(_API_PATH, headers=auth)
    assert r.status_code == 401
    assert r.json()["code"] == "invalid_api_key"


@pytest.mark.usefixtures("trust_proxy")
async def test_remote_with_invalid_key_is_rejected(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    await ak.mint(svc.cache, label="exists")
    r = await server.get(_API_PATH, headers=_remote({"Authorization": "Bearer nmcp_bogus.token"}))
    assert r.status_code == 401
    assert r.json()["code"] == "invalid_api_key"


@pytest.mark.parametrize(
    "content_type",
    ["application/x-www-form-urlencoded", "multipart/form-data; boundary=x", "text/plain"],
)
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_loopback_cookie_with_form_body_is_csrf_blocked(
    live: tuple[LiveServer, AggregatorService], method: str, content_type: str
) -> None:
    server, _ = live
    headers = {"Cookie": "notesmcp_session=x", "Content-Type": content_type}
    r = await server.request(method, _REGISTER_PATH, headers=headers, content=b"display_name=x")
    assert r.status_code == 403
    assert r.json()["code"] == "csrf_blocked"


async def test_loopback_cookie_with_json_body_passes_csrf(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    r = await server.post(
        _REGISTER_PATH, json={"display_name": "x"}, headers={"Cookie": "notesmcp_session=x"}
    )
    assert r.status_code == 200
    assert r.json()["prefix"] == "__local__"


async def test_loopback_cookie_with_same_origin_marker_passes_csrf(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    r = await server.post(
        _REGISTER_PATH,
        data={"display_name": "x"},
        headers={"Cookie": "notesmcp_session=x", "X-Requested-With": "NotesMCP"},
    )
    assert r.status_code != 403


async def test_json_body_without_content_type_and_cookie_is_csrf_blocked(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, _ = live
    r = await server.post(
        _REGISTER_PATH, content=b'{"display_name": "x"}', headers={"Cookie": "notesmcp_session=x"}
    )
    assert r.status_code == 403
    assert r.json()["code"] == "csrf_blocked"


async def test_json_body_without_content_type_is_refused_by_veloce(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    """No cookie, so the gate lets it through; Veloce 0.21 then refuses the body."""
    server, _ = live
    r = await server.post(_REGISTER_PATH, content=b'{"display_name": "x"}')
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation"
    assert "Expected a JSON body" in body["details"]["reason"]
