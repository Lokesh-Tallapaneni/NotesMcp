"""Two reviews of the same change at once: one wins, the other is told it was already reviewed."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NOTESMCP_TRUST_PROXY_HEADERS", "NOTESMCP_ALLOWED_HOSTS", "NOTESMCP_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
async def live() -> AsyncIterator[tuple[LiveServer, AggregatorService]]:
    svc = await _build_aggregator()
    async with LiveServer(create_app(service=svc)) as server:
        yield server, svc


async def _edited_by_agent(server: LiveServer, svc: AggregatorService) -> tuple[str, int]:
    agent = await ak.mint(svc.cache, label="bot", scope="write", kind="agent")
    headers = {"Authorization": f"Bearer {agent.token}"}
    made = await server.post(
        "/api/v1/items", json={"title": "orig", "is_task": True}, headers=headers
    )
    item = str(made.json()["id"])
    await server.request("PATCH", f"/api/v1/items/{item}", json={"title": "agent"}, headers=headers)
    changes = (await server.get("/api/v1/inbox/changes")).json()["changes"]
    return item, int(next(c for c in changes if c["op"] == "update_item")["id"])


async def test_two_simultaneous_reverts_apply_once(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    item, change = await _edited_by_agent(server, svc)
    url = f"/api/v1/inbox/changes/{change}/revert"
    first, second = await asyncio.gather(server.post(url), server.post(url))
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    loser = first if first.status_code == 409 else second
    assert loser.json()["code"] == "already_reviewed"
    history: Any = (await server.get(f"/api/v1/items/{item}/history")).json()
    rows = history.get("changes", history.get("history", history))
    assert [r["op"] for r in rows].count("update_item") == 2  # the agent's edit and one revert


async def test_two_simultaneous_accepts_succeed_once(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    _, change = await _edited_by_agent(server, svc)
    url = f"/api/v1/inbox/changes/{change}/accept"
    first, second = await asyncio.gather(server.post(url), server.post(url))
    assert sorted([first.status_code, second.status_code]) == [200, 409]


async def test_one_review_after_another_still_works(
    live: tuple[LiveServer, AggregatorService],
) -> None:
    server, svc = live
    _, change = await _edited_by_agent(server, svc)
    assert (await server.post(f"/api/v1/inbox/changes/{change}/accept")).status_code == 200
    again = await server.post(f"/api/v1/inbox/changes/{change}/accept")
    assert again.json()["code"] == "already_reviewed"
