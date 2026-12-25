"""C26: an Undo in Review can itself be undone: the change is applied again and waits in Review."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"


def _agent(client: TestClient) -> dict[str, str]:  # noqa: F811
    cache = client.app.state.service.cache
    token = asyncio.run(ak.mint(cache, label="bot", scope="write", kind="agent")).token
    return {**H, "Authorization": f"Bearer {token}"}


def _pending(client: TestClient) -> list[dict[str, object]]:  # noqa: F811
    return list(client.get(f"{P}/changes?review=pending", headers=H).json()["items"])


def _title(client: TestClient, item: str) -> str:  # noqa: F811
    return str(client.get(f"{P}/items/{item}", headers=H).json()["item"]["title"])


def _agent_renames(client: TestClient) -> tuple[str, int]:  # noqa: F811
    item = client.post(f"{P}/items", json={"title": "Pay rent", "is_task": True}, headers=H)
    item_id = str(item.json()["id"])
    client.patch(
        f"{P}/items/{item_id}", json={"title": "Pay rent on the 1st"}, headers=_agent(client)
    )
    change = next(c for c in _pending(client) if c["item_id"] == item_id)
    return item_id, int(str(change["id"]))


def test_putting_an_undone_change_back_applies_it_and_returns_it_to_review(
    client: TestClient,  # noqa: F811
) -> None:
    item, change = _agent_renames(client)
    assert client.post(f"{P}/changes/{change}/revert", json={}, headers=H).status_code == 200
    assert _title(client, item) == "Pay rent"
    r = client.post(f"{P}/changes/{change}/restore", json={}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json() == {"id": change, "item_id": item, "review_state": None}
    assert _title(client, item) == "Pay rent on the 1st"
    assert [c["id"] for c in _pending(client)] == [change]


def test_only_a_settled_change_can_be_put_back(client: TestClient) -> None:  # noqa: F811
    item, change = _agent_renames(client)
    r = client.post(f"{P}/changes/{change}/restore", json={}, headers=H)
    assert r.status_code == 409
    # A kept change returns to Review; the item keeps what the change wrote.
    client.post(f"{P}/changes/{change}/accept", json={}, headers=H)
    assert _pending(client) == []
    assert client.post(f"{P}/changes/{change}/restore", json={}, headers=H).status_code == 200
    assert [c["id"] for c in _pending(client)] == [change]
    assert _title(client, item) == "Pay rent on the 1st"


def test_putting_back_never_overwrites_an_edit_made_after_the_undo(
    client: TestClient,  # noqa: F811
) -> None:
    item, change = _agent_renames(client)
    client.post(f"{P}/changes/{change}/revert", json={}, headers=H)
    client.patch(f"{P}/items/{item}", json={"title": "Pay rent today"}, headers=H)
    r = client.post(f"{P}/changes/{change}/restore", json={}, headers=H)
    assert r.status_code == 409
    assert "title changed since" in r.text
    assert _title(client, item) == "Pay rent today"
    assert _pending(client) == []


def test_putting_back_an_undone_create_brings_the_item_back(client: TestClient) -> None:  # noqa: F811
    made = client.post(
        f"{P}/items", json={"title": "Agent's idea", "is_task": True}, headers=_agent(client)
    )
    item = str(made.json()["id"])
    change = int(str(next(c for c in _pending(client) if c["item_id"] == item)["id"]))
    client.post(f"{P}/changes/{change}/revert", json={}, headers=H)
    assert client.get(f"{P}/items/{item}", headers=H).json()["item"]["archived"] is True
    assert client.post(f"{P}/changes/{change}/restore", json={}, headers=H).status_code == 200
    assert client.get(f"{P}/items/{item}", headers=H).json()["item"]["archived"] is False
    assert [c["id"] for c in _pending(client)] == [change]
