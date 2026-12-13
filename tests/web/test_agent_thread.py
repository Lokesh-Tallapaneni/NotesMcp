"""GET /api/v1/agents/messages without with_prefix: the admin view of all agent messages."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
pytestmark = pytest.mark.usefixtures("agents_talk_without_approval")


def _send(client: TestClient, from_prefix: str, to_prefix: str, body: str) -> None:  # noqa: F811
    cache = client.app.state.service.cache

    async def go() -> None:
        for prefix in (from_prefix, to_prefix):
            await messaging.register(cache, prefix=prefix, display_name=prefix)
        await messaging.send(
            cache, WakeRegistry(), from_prefix=from_prefix, to_prefix=to_prefix, body=body
        )

    asyncio.run(go())


def test_the_thread_is_empty_before_anyone_talks(client: TestClient) -> None:  # noqa: F811
    assert client.get("/api/v1/agents/messages", headers=H).json()["items"] == []


def test_the_thread_lists_messages_across_pairs_newest_first(client: TestClient) -> None:  # noqa: F811
    _send(client, "alpha", "beta", "first")
    _send(client, "gamma", "alpha", "second")
    data = client.get("/api/v1/agents/messages", headers=H).json()
    assert [m["body"] for m in data["items"]] == ["second", "first"]
    assert data["items"][0]["from_prefix"] == "gamma"


def test_the_limit_caps_the_thread(client: TestClient) -> None:  # noqa: F811
    for i in range(3):
        _send(client, "alpha", "beta", f"m{i}")
    data = client.get("/api/v1/agents/messages", params={"limit": 2}, headers=H).json()
    assert [m["body"] for m in data["items"]] == ["m2", "m1"]


def test_a_read_scoped_key_cannot_read_the_thread(client: TestClient) -> None:  # noqa: F811
    _send(client, "alpha", "beta", "secret")
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="reader", scope="read")).token
    r = client.get("/api/v1/agents/messages", headers={**H, "Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def test_the_all_agents_view_shares_the_peer_view_shape(client: TestClient) -> None:  # noqa: F811
    _send(client, "alpha", "beta", "hello")
    everyone = client.get("/api/v1/agents/messages", headers=H).json()
    assert set(everyone) == {"items", "next_cursor", "limit", "total"}
    assert everyone["next_cursor"] is None
    _send(client, "gamma", "beta", "later")
    full = client.get("/api/v1/agents/messages", params={"limit": 1}, headers=H).json()
    params = {"limit": 1, "cursor": full["next_cursor"]}
    rest = client.get("/api/v1/agents/messages", params=params, headers=H).json()
    assert [m["body"] for m in full["items"] + rest["items"]] == ["later", "hello"]
    assert rest["next_cursor"] is None


def test_the_thread_route_is_gone(client: TestClient) -> None:  # noqa: F811
    assert client.get("/api/v1/agents/thread", headers=H).status_code in {404, 405}


def test_a_read_scoped_key_still_reads_its_own_peer_thread(client: TestClient) -> None:  # noqa: F811
    _send(client, "alpha", "beta", "hi")
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="reader", scope="read")).token
    r = client.get(
        "/api/v1/agents/messages",
        params={"with_prefix": "alpha"},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200
