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


def _set(client: TestClient, item: str, level: str | None):  # noqa: F811
    return client.patch(f"/api/v1/items/{item}", json={"priority": level}, headers=H)


def _priorities(client: TestClient) -> dict[str, str]:  # noqa: F811
    return json.loads(client.get("/api/v1/export", headers=H).body)["priorities"]


@pytest.mark.parametrize("level", ["urgent", "high", "medium", "low"])
def test_each_level_can_be_set_and_is_listed(client: TestClient, level: str) -> None:  # noqa: F811
    item = _make(client)
    assert _set(client, item, level).status_code == 200
    assert _priorities(client) == {item: level}


def test_changing_the_level_replaces_it_and_null_clears_it(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    _set(client, item, "low")
    _set(client, item, "urgent")
    assert _priorities(client) == {item: "urgent"}
    assert _set(client, item, None).status_code == 200
    assert _set(client, item, "none").status_code == 422
    assert _priorities(client) == {}


@pytest.mark.parametrize("level", ["", "critical", "HIGH", "1"])
def test_an_unknown_level_is_rejected_and_nothing_changes(client: TestClient, level: str) -> None:  # noqa: F811
    item = _make(client)
    r = _set(client, item, level)
    assert r.status_code in {400, 422} and "priority" in r.text
    assert _priorities(client) == {}


def test_an_unknown_item_is_a_404(client: TestClient) -> None:  # noqa: F811
    assert _set(client, "01JZZZZZZZZZZZZZZZZZZZZZZZ", "high").status_code == 404


def test_the_task_list_and_item_view_carry_the_priority(client: TestClient) -> None:  # noqa: F811
    hot, plain = _make(client, "Hot"), _make(client, "Plain")
    _set(client, hot, "high")
    tasks = {
        t["id"]: t["priority"] for t in client.get("/api/ui/tasks/view", headers=H).json()["items"]
    }
    assert tasks == {hot: "high", plain: None}
    assert client.get(f"/api/ui/items/{hot}/view", headers=H).json()["priority"] == "high"
    assert client.get(f"/api/ui/items/{plain}/view", headers=H).json()["priority"] is None


def test_the_export_includes_priorities(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    _set(client, item, "medium")
    assert json.loads(client.get("/api/v1/export", headers=H).body)["priorities"] == {
        item: "medium"
    }


def test_a_read_only_key_cannot_set_a_priority(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    r = client.patch(
        f"/api/v1/items/{item}",
        json={"priority": "high"},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403
    assert _priorities(client) == {}


def test_purging_an_archived_item_drops_its_priority(client: TestClient) -> None:  # noqa: F811
    item, keeper = _make(client), _make(client, "Keeper")
    _set(client, item, "high")
    _set(client, keeper, "low")
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    deleted = client.post("/api/v1/archive/purge", json={"ids": [item]}, headers=H)
    assert deleted.json()["deleted"] == [item]
    assert _priorities(client) == {keeper: "low"}


def test_a_saved_view_can_order_by_priority(client: TestClient) -> None:  # noqa: F811
    ok = client.post(
        "/api/v1/saved-views",
        json={"scope": "tasks", "name": "Hot first", "state": {"order": "priority"}},
        headers=H,
    )
    assert ok.status_code == 201 and ok.json()["state"] == {"order": "priority"}
    bad = client.post(
        "/api/v1/saved-views",
        json={"scope": "tasks", "name": "Nope", "state": {"order": "urgency"}},
        headers=H,
    )
    assert bad.status_code in {400, 422}
