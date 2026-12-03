"""Item priorities: set, clear, validate, and show up in the task and item payloads."""

from __future__ import annotations

import asyncio
import json

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str = "T") -> str:  # noqa: F811
    return str(
        client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H).json()["id"]
    )


def _set(client: TestClient, item: str, level: str):  # noqa: F811
    return client.post(f"/api/v1/items/{item}/priority", json={"level": level}, headers=H)


@pytest.mark.parametrize("level", ["urgent", "high", "medium", "low"])
def test_each_level_can_be_set_and_is_listed(client: TestClient, level: str) -> None:  # noqa: F811
    item = _make(client)
    assert _set(client, item, level).json() == {"priority": level}
    assert client.get("/api/v1/priorities", headers=H).json()["priorities"] == {item: level}


def test_changing_the_level_replaces_it_and_none_clears_it(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    _set(client, item, "low")
    _set(client, item, "urgent")
    assert client.get("/api/v1/priorities", headers=H).json()["priorities"] == {item: "urgent"}
    assert _set(client, item, "none").json() == {"priority": None}
    assert client.get("/api/v1/priorities", headers=H).json()["priorities"] == {}


@pytest.mark.parametrize("level", ["", "critical", "HIGH", "1"])
def test_an_unknown_level_is_rejected_and_nothing_changes(client: TestClient, level: str) -> None:  # noqa: F811
    item = _make(client)
    r = _set(client, item, level)
    assert r.status_code in {400, 422} and "level" in r.text
    assert client.get("/api/v1/priorities", headers=H).json()["priorities"] == {}


def test_an_unknown_item_is_a_404(client: TestClient) -> None:  # noqa: F811
    assert _set(client, "01JZZZZZZZZZZZZZZZZZZZZZZZ", "high").status_code == 404


def test_the_task_list_and_item_view_carry_the_priority(client: TestClient) -> None:  # noqa: F811
    hot, plain = _make(client, "Hot"), _make(client, "Plain")
    _set(client, hot, "high")
    tasks = {
        t["id"]: t["priority"] for t in client.get("/api/v1/tasks/view", headers=H).json()["tasks"]
    }
    assert tasks == {hot: "high", plain: None}
    assert client.get(f"/api/v1/items/{hot}/view", headers=H).json()["priority"] == "high"
    assert client.get(f"/api/v1/items/{plain}/view", headers=H).json()["priority"] is None


def test_the_export_includes_priorities(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    _set(client, item, "medium")
    assert json.loads(client.get("/api/v1/export", headers=H).body)["priorities"] == {
        item: "medium"
    }


def test_a_read_only_key_cannot_set_a_priority(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    r = client.post(
        f"/api/v1/items/{item}/priority",
        json={"level": "high"},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403
    assert client.get("/api/v1/priorities", headers=H).json()["priorities"] == {}


def test_purging_an_archived_item_drops_its_priority(client: TestClient) -> None:  # noqa: F811
    item, keeper = _make(client), _make(client, "Keeper")
    _set(client, item, "high")
    _set(client, keeper, "low")
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    deleted = client.post("/api/v1/archive/delete", json={"ids": [item]}, headers=H)
    assert deleted.json()["deleted"] == [item]
    assert client.get("/api/v1/priorities", headers=H).json()["priorities"] == {keeper: "low"}


def test_a_saved_view_can_order_by_priority(client: TestClient) -> None:  # noqa: F811
    ok = client.post(
        "/api/v1/saved-views", json={"name": "Hot first", "state": {"order": "priority"}}, headers=H
    )
    assert ok.status_code == 200 and ok.json()["state"] == {"order": "priority"}
    bad = client.post(
        "/api/v1/saved-views", json={"name": "Nope", "state": {"order": "urgency"}}, headers=H
    )
    assert bad.status_code in {400, 422}
