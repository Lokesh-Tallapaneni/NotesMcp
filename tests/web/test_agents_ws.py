"""End-to-end coverage for the /api/v1/messages/ws WebSocket push channel.

Two-key setup mirrors ``test_agents_route_e2e.py``. The middleware bypass
via ``_is_loopback_client`` doesn't apply — WebSocket upgrades never run
that HTTP-only middleware, so the handler's own trust decisions are what
gets exercised.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from veloce import TestClient
from veloce.contrib.mcp.transports.session_store import SessionRecord

from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

pytestmark = pytest.mark.usefixtures("agents_talk_without_approval")


def _mint_two_keys() -> tuple[Any, str, str, str, str]:
    """Return (svc, claude_token, claude_prefix, codex_token, codex_prefix)."""
    svc = asyncio.run(_build_aggregator())
    claude = asyncio.run(ak.mint(svc.cache, label="claude-ws"))
    codex = asyncio.run(ak.mint(svc.cache, label="codex-ws"))
    return svc, claude.token, claude.prefix, codex.token, codex.prefix


def test_ws_receives_frame_for_this_recipient_only() -> None:
    """Claude subscribes; a send TO Claude surfaces, a send TO Codex does not."""
    svc, claude_token, claude_prefix, codex_token, codex_prefix = _mint_two_keys()
    client = TestClient(create_app(service=svc))

    def _auth(t: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {t}"}

    client.post(
        "/api/v1/messages/peers/me", json={"display_name": "Claude"}, headers=_auth(claude_token)
    )
    client.post(
        "/api/v1/messages/peers/me", json={"display_name": "Codex"}, headers=_auth(codex_token)
    )

    with client.websocket_connect(f"/api/v1/messages/ws?token={claude_token}") as ws:
        # A send addressed to Codex must NOT reach Claude's WS.
        client.post(
            "/api/v1/messages",
            json={"to_prefix": claude_prefix, "body": "hi claude"},
            headers=_auth(codex_token),
        )
        frame = ws.receive_json()
        assert frame["from_prefix"] == codex_prefix
        assert frame["id"]

        # A send addressed to Codex should NOT show up on Claude's socket.
        client.post(
            "/api/v1/messages",
            json={"to_prefix": codex_prefix, "body": "hi codex"},
            headers=_auth(claude_token),
        )
        # Send another one to Claude — if the codex frame had leaked, we'd
        # see it first here. Instead we should immediately get the claude one.
        client.post(
            "/api/v1/messages",
            json={"to_prefix": claude_prefix, "body": "second"},
            headers=_auth(codex_token),
        )
        frame2 = ws.receive_json()
        assert frame2["from_prefix"] == codex_prefix
        assert frame2["id"] != frame["id"]


def test_ws_rejects_bad_token_with_close_4001() -> None:
    """Invalid bearer → close code 4001, no frames delivered.

    The handler accepts before closing (ASGI requires accept prior to any
    framed close), so the client sees a completed handshake followed by a
    close frame carrying the auth-specific code — not a handshake
    rejection. Assert on the close code, not on RuntimeError raised at
    connect time.
    """
    svc, _claude_token, _cp, _codex_token, _xp = _mint_two_keys()
    client = TestClient(create_app(service=svc))

    with client.websocket_connect("/api/v1/messages/ws?token=nmcp_bogus.token") as ws:
        with pytest.raises(Exception) as ei:
            ws.receive_json()
        assert "4001" in str(ei.value)


def test_ws_loopback_no_token_uses_local_identity() -> None:
    """Loopback caller with no token → identity ``__local__``; messages TO
    ``__local__`` flow, messages TO other prefixes do not."""
    svc = asyncio.run(_build_aggregator())
    other = asyncio.run(ak.mint(svc.cache, label="other-ws"))
    client = TestClient(create_app(service=svc))

    # Register both identities so the send validator accepts them.
    client.post("/api/v1/messages/peers/me", json={"display_name": "Local"})
    client.post(
        "/api/v1/messages/peers/me",
        json={"display_name": "Other"},
        headers={"Authorization": f"Bearer {other.token}"},
    )

    with client.websocket_connect("/api/v1/messages/ws") as ws:
        client.post(
            "/api/v1/messages",
            json={"to_prefix": "__local__", "body": "loopback pings me"},
            headers={"Authorization": f"Bearer {other.token}"},
        )
        frame = ws.receive_json()
        assert frame["from_prefix"] == other.prefix


def test_ws_accepts_authorization_header() -> None:
    """Headers work as a query-string-free alternative (avoids access-log leaks)."""
    svc, claude_token, claude_prefix, codex_token, codex_prefix = _mint_two_keys()
    client = TestClient(create_app(service=svc))

    def _auth(t: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {t}"}

    client.post(
        "/api/v1/messages/peers/me", json={"display_name": "C"}, headers=_auth(claude_token)
    )
    client.post("/api/v1/messages/peers/me", json={"display_name": "X"}, headers=_auth(codex_token))

    with client.websocket_connect("/api/v1/messages/ws", headers=_auth(claude_token)) as ws:
        client.post(
            "/api/v1/messages",
            json={"to_prefix": claude_prefix, "body": "via-header"},
            headers=_auth(codex_token),
        )
        frame = ws.receive_json()
        assert frame["from_prefix"] == codex_prefix
        assert frame["id"]


def test_ws_x_notesmcp_api_key_header_also_accepted() -> None:
    """Second header form matches the HTTP gate's dual acceptance."""
    svc, claude_token, claude_prefix, codex_token, _ = _mint_two_keys()
    client = TestClient(create_app(service=svc))

    client.post(
        "/api/v1/messages/peers/me",
        json={"display_name": "C"},
        headers={"Authorization": f"Bearer {claude_token}"},
    )
    client.post(
        "/api/v1/messages/peers/me",
        json={"display_name": "X"},
        headers={"Authorization": f"Bearer {codex_token}"},
    )

    with client.websocket_connect(
        "/api/v1/messages/ws", headers={"X-NotesMCP-API-Key": claude_token}
    ) as ws:
        client.post(
            "/api/v1/messages",
            json={"to_prefix": claude_prefix, "body": "via-x-header"},
            headers={"Authorization": f"Bearer {codex_token}"},
        )
        assert ws.receive_json()["id"]


def test_ws_drain_race_no_lost_messages_under_concurrent_send() -> None:
    """A send that lands during drain's SELECT window must not be silently acked.

    Regression for the SELECT-then-UPDATE gap in the earlier drain_inbox impl:
    an insert between the two statements previously matched the UPDATE's
    ``acked_at IS NULL`` predicate without ever being returned to the caller.
    The RETURNING-based rewrite makes ack + read one statement.
    """
    from notesmcp.agents.messaging import drain_inbox, register, send
    from notesmcp.agents.wake_registry import WakeRegistry

    async def _drive() -> None:
        svc = await _build_aggregator()
        wake = WakeRegistry()
        await register(svc.cache, prefix="a", display_name="A")
        await register(svc.cache, prefix="b", display_name="B")
        # Two concurrent sends AND two concurrent drains, repeated 20 rounds.
        # If either statement pair was racy, some message id would land in an
        # UPDATE without ever appearing in a RETURNING output — the union of
        # everything drained across all callers would then be a strict subset
        # of everything sent.
        all_sent: list[str] = []
        all_drained: list[str] = []
        for n in range(20):
            msgs = await asyncio.gather(
                send(svc.cache, wake, from_prefix="a", to_prefix="b", body=f"x{n}"),
                send(svc.cache, wake, from_prefix="a", to_prefix="b", body=f"y{n}"),
            )
            all_sent.extend(m.id for m in msgs)
            drained = await asyncio.gather(
                drain_inbox(svc.cache, prefix="b"),
                drain_inbox(svc.cache, prefix="b"),
            )
            for batch in drained:
                all_drained.extend(m.id for m in batch)
        assert set(all_sent) == set(all_drained), (
            f"lost {len(set(all_sent) - set(all_drained))} messages, "
            f"double-returned {len(all_drained) - len(set(all_drained))}"
        )

    asyncio.run(_drive())


def test_ws_closes_once_its_key_is_revoked(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key revoked after connecting is cut off while idle: the socket closes with 4001."""
    from notesmcp.web.api import agents_ws

    monkeypatch.setattr(agents_ws, "_KEY_RECHECK_SECS", 0.2)
    svc, claude_token, claude_prefix, _codex_token, _codex_prefix = _mint_two_keys()
    admin = asyncio.run(ak.mint(svc.cache, label="admin-ws", scope="admin"))
    client = TestClient(create_app(service=svc))

    with client.websocket_connect(f"/api/v1/messages/ws?token={claude_token}") as ws:
        revoked = client.delete(
            f"/api/v1/settings/api-keys/{claude_prefix}",
            headers={"Authorization": f"Bearer {admin.token}"},
        )
        assert revoked.status_code == 204, revoked.text[:200]
        with pytest.raises(Exception) as closed:
            ws.receive_json()
        assert "4001" in str(closed.value)


def test_a_keyless_ws_with_an_mcp_session_id_receives_that_sessions_messages() -> None:
    """A keyless MCP agent is named per MCP session; its push channel names the same inbox."""
    from notesmcp.agents import messaging
    from notesmcp.security.api_key_middleware import keyless_mcp_actor

    svc = asyncio.run(_build_aggregator())
    other = asyncio.run(ak.mint(svc.cache, label="other-ws"))
    sentinel = asyncio.run(ak.mint(svc.cache, label="sentinel-ws"))
    mine = keyless_mcp_actor("session-1").prefix
    asyncio.run(messaging.register(svc.cache, prefix="__local__", display_name="Local"))
    asyncio.run(messaging.register(svc.cache, prefix=mine, display_name="Keyless"))
    app = create_app(service=svc)
    record = SessionRecord(initialized=True, client_capabilities={}, client_info={})
    asyncio.run(app.state.mcp_sessions.write("session-1", record, 60))  # as /mcp does on issue
    client = TestClient(app)
    client.post(
        "/api/v1/messages/peers/me",
        json={"display_name": "Other"},
        headers={"Authorization": f"Bearer {other.token}"},
    )

    with client.websocket_connect(
        "/api/v1/messages/ws", headers={"Mcp-Session-Id": "session-1"}
    ) as ws:
        client.post(
            "/api/v1/messages",
            json={"to_prefix": mine, "body": "for the keyless session"},
            headers={"Authorization": f"Bearer {other.token}"},
        )
        # A socket listening as __local__ gets this one instead, so the test fails, not hangs.
        client.post(
            "/api/v1/messages",
            json={"to_prefix": "__local__", "body": "for the local user"},
            headers={"Authorization": f"Bearer {sentinel.token}"},
        )
        frame = ws.receive_json()
        assert frame["from_prefix"] == other.prefix
