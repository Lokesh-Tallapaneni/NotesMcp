"""End-to-end coverage for /api/v1/agents/* over the Veloce HTTP surface.

Exercises the full path: API-key gate → operation handler → messaging.py →
SQLite. Two distinct API keys are minted to simulate Claude and Codex
talking to each other.

Tests are sync (not ``@pytest.mark.asyncio``) because Veloce's TestClient
creates its own loop; mixing the two yields a "loop is already running" race.
Async setup happens through ``asyncio.run`` before the TestClient is built.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.security import api_key_middleware as akmw
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _client_with_minted_keys(
    monkeypatch: pytest.MonkeyPatch, *, defeat_loopback: bool
) -> tuple[TestClient, Any, str, str]:
    """Return (client, svc, claude_token, codex_token) with two minted API keys.

    ``defeat_loopback=True`` patches ``_is_loopback_client`` to False so the
    API-key gate actually evaluates — otherwise the TestClient (host=
    ``testclient``) bypasses authentication.
    """
    svc = asyncio.run(_build_aggregator())
    minted_claude = asyncio.run(ak.mint(svc.cache, label="claude-e2e"))
    minted_codex = asyncio.run(ak.mint(svc.cache, label="codex-e2e"))
    app = create_app(service=svc)
    if defeat_loopback:
        monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    return TestClient(app), svc, minted_claude.token, minted_codex.token


@pytest.fixture
def two_keys_client(
    monkeypatch: pytest.MonkeyPatch, agents_talk_without_approval: None
) -> Iterator[tuple[TestClient, str, str]]:
    """Two-API-key fixture with the loopback bypass disabled so /api/v1/agents/*
    actually exercises the API-key middleware (their pair chat is Auto)."""
    client, _svc, claude_token, codex_token = _client_with_minted_keys(
        monkeypatch, defeat_loopback=True
    )
    yield client, claude_token, codex_token


def test_loopback_register_uses_local_identity() -> None:
    """Loopback client without a key gets the reserved __local__ identity."""
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    r = client.post("/api/v1/messages/peers/me", json={"display_name": "Local"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["prefix"] == "__local__"
    assert body["display_name"] == "Local"


def test_send_message_answers_waiting_for_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    """A first message between two agents waits for the person, and the sender is told so."""
    client, _svc, claude_token, codex_token = _client_with_minted_keys(
        monkeypatch, defeat_loopback=True
    )
    claude = {"Authorization": f"Bearer {claude_token}"}
    codex = {"Authorization": f"Bearer {codex_token}"}
    client.post("/api/v1/messages/peers/me", json={"display_name": "Claude"}, headers=claude)
    r = client.post("/api/v1/messages/peers/me", json={"display_name": "Codex"}, headers=codex)
    codex_prefix = r.json()["prefix"]
    r = client.post(
        "/api/v1/messages", json={"to_prefix": codex_prefix, "body": "hi"}, headers=claude
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "waiting_for_approval"
    assert r.json()["chat_id"].startswith("pair:")
    r = client.post("/api/v1/messages/receive", json={"wait_secs": 0}, headers=codex)
    assert r.json()["messages"] == []


def test_two_keys_mutual_messaging(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    """Claude → Codex → reply → ack, with two distinct API tokens."""
    client, claude_token, codex_token = two_keys_client

    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    # Both agents register their display names.
    r = client.post(
        "/api/v1/messages/peers/me", json={"display_name": "Claude"}, headers=_auth(claude_token)
    )
    assert r.status_code == 200, r.text
    claude_prefix = r.json()["prefix"]

    r = client.post(
        "/api/v1/messages/peers/me", json={"display_name": "Codex"}, headers=_auth(codex_token)
    )
    assert r.status_code == 200, r.text
    codex_prefix = r.json()["prefix"]
    assert claude_prefix != codex_prefix

    # Claude sends a message to Codex.
    r = client.post(
        "/api/v1/messages",
        json={"to_prefix": codex_prefix, "body": "hi codex"},
        headers=_auth(claude_token),
    )
    assert r.status_code == 201, r.text
    first_id = r.json()["id"]

    # Codex polls and sees the message.
    r = client.post("/api/v1/messages/receive", json={"wait_secs": 0}, headers=_auth(codex_token))
    assert r.status_code == 200, r.text
    inbox = r.json()["messages"]
    assert len(inbox) == 1
    assert inbox[0]["from_prefix"] == claude_prefix
    assert inbox[0]["body"] == "hi codex"

    # Codex acks AND sends a threaded reply.
    r = client.post(
        "/api/v1/messages/ack", json={"message_ids": [first_id]}, headers=_auth(codex_token)
    )
    assert r.status_code == 200, r.text

    r = client.post(
        "/api/v1/messages",
        json={
            "to_prefix": claude_prefix,
            "body": "hi back claude",
            "reply_to": first_id,
        },
        headers=_auth(codex_token),
    )
    assert r.status_code == 201, r.text

    # Claude polls and sees the threaded reply.
    r = client.post("/api/v1/messages/receive", json={"wait_secs": 0}, headers=_auth(claude_token))
    assert r.status_code == 200, r.text
    inbox = r.json()["messages"]
    assert len(inbox) == 1
    assert inbox[0]["from_prefix"] == codex_prefix
    assert inbox[0]["reply_to"] == first_id


def test_non_loopback_no_token_returns_401(monkeypatch: pytest.MonkeyPatch) -> None:
    """The /api/v1/agents/* surface is gated by the existing API-key middleware."""
    svc = asyncio.run(_build_aggregator())
    asyncio.run(ak.mint(svc.cache, label="seed"))  # has_any_active_key() must be True
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    client = TestClient(create_app(service=svc))
    r = client.post("/api/v1/messages/peers/me", json={"display_name": "anon"})
    assert r.status_code == 401, r.text


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_pair(client: TestClient, claude_token: str, codex_token: str) -> tuple[str, str]:
    prefixes = []
    for token, name in ((claude_token, "Claude"), (codex_token, "Codex")):
        r = client.post(
            "/api/v1/messages/peers/me", json={"display_name": name}, headers=_auth(token)
        )
        assert r.status_code == 200, r.text
        prefixes.append(r.json()["prefix"])
    return prefixes[0], prefixes[1]


def test_truncated_drains_deliver_every_message_exactly_once(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, _ = _register_pair(client, claude_token, codex_token)
    sent = [f"m{n}" for n in range(5)]
    for body in sent:
        r = client.post(
            "/api/v1/messages",
            json={"to_prefix": claude_prefix, "body": body},
            headers=_auth(codex_token),
        )
        assert r.status_code == 201, r.text
    received: list[str] = []
    lease = None
    for _ in range(10):
        r = client.post(
            "/api/v1/messages/drain",
            json={"max_messages": 2, "ack": lease},
            headers=_auth(claude_token),
        )
        assert r.status_code == 200, r.text
        received += [m["body"] for m in r.json()["messages"]]
        lease = r.json()["lease"]
        if not r.json()["truncated"]:
            break
    assert received == sent
    # The last batch is acked by naming its lease; then nothing is left to hand out.
    r = client.post("/api/v1/messages/drain", json={"ack": lease}, headers=_auth(claude_token))
    assert r.json() == {"messages": [], "truncated": False, "lease": None}
    unread = client.post(
        "/api/v1/messages/receive", json={"wait_secs": 0}, headers=_auth(claude_token)
    )
    assert unread.json()["messages"] == []


def test_connected_keys_needs_an_admin_key(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = asyncio.run(_build_aggregator())
    reader = asyncio.run(ak.mint(svc.cache, label="reader", scope="read"))
    admin = asyncio.run(ak.mint(svc.cache, label="admin", scope="admin"))
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    client = TestClient(create_app(service=svc))
    r = client.get("/api/v1/api-keys/connected", headers=_auth(reader.token))
    assert r.status_code == 403 and r.json()["code"] == "insufficient_scope"
    r = client.get("/api/v1/api-keys/connected", headers=_auth(admin.token))
    assert r.status_code == 200, r.text
    assert {k["label"] for k in r.json()["items"]} == {"reader", "admin"}


def test_message_history_cursor_ends(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, codex_prefix = _register_pair(client, claude_token, codex_token)
    for n in range(3):
        r = client.post(
            "/api/v1/messages",
            json={"to_prefix": claude_prefix, "body": f"m{n}"},
            headers=_auth(codex_token),
        )
        assert r.status_code == 201, r.text

    def page(**params: Any) -> dict[str, Any]:
        r = client.get(
            "/api/v1/messages",
            params={"with_prefix": codex_prefix, **params},
            headers=_auth(claude_token),
        )
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body

    full = page(limit=2)
    assert len(full["items"]) == 2 and full["next_cursor"] is not None
    rest = page(limit=2, cursor=full["next_cursor"])
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    assert full["items"][-1]["id"] != rest["items"][0]["id"]


@pytest.mark.usefixtures("agents_talk_without_approval")
def test_every_agents_history_pages_to_the_end() -> None:
    svc = asyncio.run(_build_aggregator())

    async def seed() -> None:
        await messaging.register(svc.cache, prefix="codex", display_name="Codex")
        for n in range(3):
            await messaging.send(
                svc.cache, WakeRegistry(), from_prefix="claude", to_prefix="codex", body=f"m{n}"
            )

    asyncio.run(seed())
    client = TestClient(create_app(service=svc))
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(5):
        params: dict[str, Any] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        r = client.get("/api/v1/messages", params=params)
        assert r.status_code == 200, r.text
        seen += [m["id"] for m in r.json()["items"]]
        cursor = r.json()["next_cursor"]
        if cursor is None:
            break
    assert cursor is None and len(seen) == len(set(seen)) == 3


def test_a_message_to_an_unknown_agent_is_not_found(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    client, claude_token, _ = two_keys_client
    r = client.post(
        "/api/v1/messages",
        json={"to_prefix": "nosuchagent", "body": "x"},
        headers={"Authorization": f"Bearer {claude_token}"},
    )
    assert r.status_code == 404, r.text
    assert r.json()["code"] == "not_found"
    assert "nosuchagent" in r.json()["message"]


@pytest.mark.parametrize("asked", [0, -3])
def test_draining_none_or_fewer_is_refused_and_loses_no_message(
    two_keys_client: tuple[TestClient, str, str], asked: int
) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, _ = _register_pair(client, claude_token, codex_token)
    client.post(
        "/api/v1/messages",
        json={"to_prefix": claude_prefix, "body": "keep me"},
        headers=_auth(codex_token),
    )
    r = client.post(
        "/api/v1/messages/drain", json={"max_messages": asked}, headers=_auth(claude_token)
    )
    assert r.status_code == 422, r.text
    assert "max_messages" in r.json()["message"]
    r = client.post("/api/v1/messages/drain", json={}, headers=_auth(claude_token))
    assert [m["body"] for m in r.json()["messages"]] == ["keep me"]


@pytest.mark.usefixtures("agents_talk_without_approval")
def test_a_read_key_can_ack_and_drain_its_own_inbox(monkeypatch: pytest.MonkeyPatch) -> None:
    # The service lets a read key empty its own inbox; the routes asked for write, so a read-only
    # agent's unread count climbed until every sender was refused.
    svc = asyncio.run(_build_aggregator())
    reader = asyncio.run(ak.mint(svc.cache, label="reader", scope="read", kind="agent"))
    sender = asyncio.run(ak.mint(svc.cache, label="sender", scope="write", kind="agent"))
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    for minted, name in ((reader, "Reader"), (sender, "Sender")):
        asyncio.run(messaging.register(svc.cache, prefix=minted.prefix, display_name=name))
    client = TestClient(create_app(service=svc))
    for body in ("one", "two"):
        sent = client.post(
            "/api/v1/messages",
            json={"to_prefix": reader.prefix, "body": body},
            headers=_auth(sender.token),
        )
        assert sent.status_code == 201, sent.text
    first = client.post("/api/v1/messages/receive", json={}, headers=_auth(reader.token)).json()
    acked = client.post(
        "/api/v1/messages/ack",
        json={"message_ids": [first["messages"][0]["id"]]},
        headers=_auth(reader.token),
    )
    assert acked.status_code == 200, acked.text
    drained = client.post("/api/v1/messages/drain", json={}, headers=_auth(reader.token))
    assert drained.status_code == 200, drained.text
    assert [m["body"] for m in drained.json()["messages"]] == ["two"]


def _send(client: TestClient, token: str, to: str, body: str, key: str) -> Any:
    return client.post(
        "/api/v1/messages",
        json={"to_prefix": to, "body": body, "idempotency_key": key},
        headers=_auth(token),
    )


def _inbox(client: TestClient, token: str) -> list[str]:
    r = client.post("/api/v1/messages/receive", json={"wait_secs": 0}, headers=_auth(token))
    assert r.status_code == 200, r.text
    return [m["body"] for m in r.json()["messages"]]


@pytest.mark.usefixtures("agents_talk_without_approval")
def test_a_retried_send_with_its_key_delivers_once(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, _ = _register_pair(client, claude_token, codex_token)
    first = _send(client, codex_token, claude_prefix, "ship it", "retry-1")
    again = _send(client, codex_token, claude_prefix, "ship it", "retry-1")
    assert first.status_code == again.status_code == 201, again.text
    assert first.json()["id"] == again.json()["id"]
    assert _inbox(client, claude_token) == ["ship it"]


@pytest.mark.usefixtures("agents_talk_without_approval")
def test_a_send_key_reused_for_another_message_is_409(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, _ = _register_pair(client, claude_token, codex_token)
    _send(client, codex_token, claude_prefix, "ship it", "retry-1")
    r = _send(client, codex_token, claude_prefix, "hold it", "retry-1")
    assert r.status_code == 409, r.text
    assert _inbox(client, claude_token) == ["ship it"]


@pytest.mark.usefixtures("agents_talk_without_approval")
def test_two_agents_may_use_the_same_send_key(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, codex_prefix = _register_pair(client, claude_token, codex_token)
    to_claude = _send(client, codex_token, claude_prefix, "same words", "k")
    to_codex = _send(client, claude_token, codex_prefix, "same words", "k")
    assert to_claude.status_code == to_codex.status_code == 201, to_codex.text
    assert to_claude.json()["id"] != to_codex.json()["id"]
    assert _inbox(client, codex_token) == ["same words"]


@pytest.mark.usefixtures("agents_talk_without_approval")
def test_ack_takes_several_ids_at_once(two_keys_client: tuple[TestClient, str, str]) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, _ = _register_pair(client, claude_token, codex_token)
    ids = [
        _send(client, codex_token, claude_prefix, f"m{n}", f"k{n}").json()["id"] for n in range(3)
    ]
    r = client.post(
        "/api/v1/messages/ack", json={"message_ids": ids[:2]}, headers=_auth(claude_token)
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"acked": ids[:2]}
    assert _inbox(client, claude_token) == ["m2"]


@pytest.mark.usefixtures("agents_talk_without_approval")
def test_ack_with_one_id_that_is_not_yours_acks_nothing(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    client, claude_token, codex_token = two_keys_client
    claude_prefix, codex_prefix = _register_pair(client, claude_token, codex_token)
    mine = _send(client, codex_token, claude_prefix, "mine", "k1").json()["id"]
    theirs = _send(client, claude_token, codex_prefix, "theirs", "k2").json()["id"]
    r = client.post(
        "/api/v1/messages/ack", json={"message_ids": [mine, theirs]}, headers=_auth(claude_token)
    )
    assert r.status_code == 404, r.text
    assert theirs in r.json()["message"]
    assert _inbox(client, claude_token) == ["mine"]


def test_ack_needs_at_least_one_id(two_keys_client: tuple[TestClient, str, str]) -> None:
    client, claude_token, codex_token = two_keys_client
    _register_pair(client, claude_token, codex_token)
    r = client.post("/api/v1/messages/ack", json={"message_ids": []}, headers=_auth(claude_token))
    assert r.status_code == 422, r.text


def test_broadcast_is_rate_limited_per_sender(
    two_keys_client: tuple[TestClient, str, str],
) -> None:
    from notesmcp.security.agent_rate_limit import BROADCAST_BURST

    client, claude_token, codex_token = two_keys_client
    claude_prefix, _ = _register_pair(client, claude_token, codex_token)
    for n in range(BROADCAST_BURST):
        r = client.post(
            "/api/v1/messages/broadcast", json={"body": f"b{n}"}, headers=_auth(codex_token)
        )
        assert r.status_code == 200, r.text
        assert (r.json()["sent_to"], r.json()["held"]) == ([claude_prefix], [])
    r = client.post(
        "/api/v1/messages/broadcast", json={"body": "one more"}, headers=_auth(codex_token)
    )
    assert r.status_code == 429, r.text
    assert r.json()["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) >= 1
