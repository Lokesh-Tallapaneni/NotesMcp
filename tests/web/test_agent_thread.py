"""GET /api/v1/agents/thread: the human-facing view of what agents say to each other."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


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
    assert client.get("/api/v1/agents/thread", headers=H).json()["messages"] == []


def test_the_thread_lists_messages_across_pairs_newest_first(client: TestClient) -> None:  # noqa: F811
    _send(client, "alpha", "beta", "first")
    _send(client, "gamma", "alpha", "second")
    data = client.get("/api/v1/agents/thread", headers=H).json()
    assert [m["body"] for m in data["messages"]] == ["second", "first"]
    assert data["messages"][0]["from_prefix"] == "gamma"


def test_the_limit_caps_the_thread(client: TestClient) -> None:  # noqa: F811
    for i in range(3):
        _send(client, "alpha", "beta", f"m{i}")
    data = client.get("/api/v1/agents/thread", params={"limit": 2}, headers=H).json()
    assert [m["body"] for m in data["messages"]] == ["m2", "m1"]


def test_a_read_scoped_key_cannot_read_the_thread(client: TestClient) -> None:  # noqa: F811
    _send(client, "alpha", "beta", "secret")
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="reader", scope="read")).token
    r = client.get("/api/v1/agents/thread", headers={**H, "Authorization": f"Bearer {token}"})
    assert r.status_code == 403
