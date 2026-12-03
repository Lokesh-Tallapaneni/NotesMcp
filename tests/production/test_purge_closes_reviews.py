"""Purging an item for good also closes the review of the changes made to it."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _agent(client: TestClient) -> dict[str, str]:  # noqa: F811
    cache = client.app.state.service.cache
    token = asyncio.run(ak.mint(cache, label="bot", scope="write", kind="agent")).token
    return {**H, "Authorization": f"Bearer {token}"}


def _changes(client: TestClient) -> list[dict]:  # noqa: F811
    return client.get("/api/v1/inbox/changes", headers=H).json()["changes"]


def _edited_by_agent(client: TestClient, title: str) -> str:  # noqa: F811
    agent = _agent(client)
    made = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=agent)
    item = str(made.json()["id"])
    client.patch(f"/api/v1/items/{item}", json={"title": title + " 2"}, headers=agent)
    return item


def test_a_purged_items_pending_changes_leave_the_inbox_and_the_badge(
    client: TestClient,  # noqa: F811
) -> None:
    item = _edited_by_agent(client, "doomed")
    assert _changes(client)
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    purge = client.post("/api/v1/archive/delete", json={"ids": [item]}, headers=H)
    assert purge.status_code == 200
    assert [c for c in _changes(client) if c["item_id"] == item] == []
    assert client.get("/api/v1/nav/counts", headers=H).json()["inbox"] == 0


def test_the_activity_feed_does_not_offer_to_revert_a_purged_item(
    client: TestClient,  # noqa: F811
) -> None:
    item = _edited_by_agent(client, "doomed")
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    client.post("/api/v1/archive/delete", json={"ids": [item]}, headers=H)
    events = client.get("/api/v1/activity/feed", headers=H).json()["events"]
    assert all(not e["revertable"] for e in events if e["item_id"] == item)


def test_changes_to_other_items_stay_in_the_inbox(client: TestClient) -> None:  # noqa: F811
    gone = _edited_by_agent(client, "doomed")
    kept = _edited_by_agent(client, "kept")
    client.patch(f"/api/v1/items/{gone}", json={"archived": True}, headers=H)
    client.post("/api/v1/archive/delete", json={"ids": [gone]}, headers=H)
    remaining = {c["item_id"] for c in _changes(client)}
    assert kept in remaining and gone not in remaining
