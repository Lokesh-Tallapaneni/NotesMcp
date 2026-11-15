"""A change reviewed twice says so by code; a revert refused because the item moved on does not."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _agent(client: TestClient) -> dict[str, str]:  # noqa: F811
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="bot", scope="write")).token
    return {**H, "Authorization": f"Bearer {token}"}


def _agent_edit(client: TestClient, title: str = "agent edit") -> tuple[str, int]:  # noqa: F811
    item = str(
        client.post("/api/v1/items", json={"title": "mine", "is_task": True}, headers=H).json()[
            "id"
        ]
    )
    client.patch(f"/api/v1/items/{item}", json={"title": title}, headers=_agent(client))
    (change,) = client.get("/api/v1/inbox/changes").json()["changes"]
    return item, int(change["id"])


def test_accepting_a_change_twice_is_already_reviewed(client: TestClient) -> None:  # noqa: F811
    _, change = _agent_edit(client)
    assert client.post(f"/api/v1/inbox/changes/{change}/accept", headers=H).status_code == 200
    again = client.post(f"/api/v1/inbox/changes/{change}/accept", headers=H)
    assert again.status_code == 409
    assert again.json()["code"] == "already_reviewed"


def test_reverting_a_change_twice_is_already_reviewed(client: TestClient) -> None:  # noqa: F811
    _, change = _agent_edit(client)
    assert client.post(f"/api/v1/inbox/changes/{change}/revert", headers=H).status_code == 200
    again = client.post(f"/api/v1/inbox/changes/{change}/revert", headers=H)
    assert again.status_code == 409
    assert again.json()["code"] == "already_reviewed"


def test_a_revert_refused_because_the_item_changed_since_is_a_plain_conflict(
    client: TestClient,  # noqa: F811
) -> None:
    item, change = _agent_edit(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "edited again by me"}, headers=H)
    refused = client.post(f"/api/v1/inbox/changes/{change}/revert", headers=H)
    assert refused.status_code == 409
    assert refused.json()["code"] == "conflict"
    assert "changed since" in refused.json()["message"]
