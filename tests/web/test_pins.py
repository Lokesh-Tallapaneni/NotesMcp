"""Pinned notes: a persistent, per-item flag that needs write access to change."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _note(client: TestClient, title: str = "Kickoff") -> str:  # noqa: F811
    return str(client.post("/api/v1/items", json={"title": title}, headers=H).json()["id"])


def _pinned(client: TestClient) -> list[str]:  # noqa: F811
    return client.get("/api/v1/pins", headers=H).json()["ids"]


def test_nothing_is_pinned_at_first(client: TestClient) -> None:  # noqa: F811
    assert _pinned(client) == []


def test_pinning_lists_the_item_and_unpinning_removes_it(client: TestClient) -> None:  # noqa: F811
    note = _note(client)
    assert client.post(f"/api/v1/items/{note}/pin", json={}, headers=H).json() == {"pinned": True}
    assert _pinned(client) == [note]
    assert client.post(f"/api/v1/items/{note}/unpin", json={}, headers=H).json() == {
        "pinned": False
    }
    assert _pinned(client) == []


def test_pinning_twice_keeps_one_entry_and_unpinning_an_unpinned_item_is_fine(
    client: TestClient,  # noqa: F811
) -> None:
    note = _note(client)
    for _ in range(2):
        client.post(f"/api/v1/items/{note}/pin", json={}, headers=H)
    assert _pinned(client) == [note]
    other = _note(client, "Other")
    assert client.post(f"/api/v1/items/{other}/unpin", json={}, headers=H).status_code == 200


def test_the_most_recently_pinned_comes_first(client: TestClient) -> None:  # noqa: F811
    first, second = _note(client, "A"), _note(client, "B")
    client.post(f"/api/v1/items/{first}/pin", json={}, headers=H)
    client.post(f"/api/v1/items/{second}/pin", json={}, headers=H)
    assert _pinned(client) == [second, first]


def test_pinning_an_unknown_item_is_404(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/items/01NOSUCHITEM000000000000/pin", json={}, headers=H)
    assert r.status_code == 404 and _pinned(client) == []


def test_a_read_only_key_can_list_but_not_change_pins(client: TestClient) -> None:  # noqa: F811
    note = _note(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    reader = {**H, "Authorization": f"Bearer {token}"}
    assert client.post(f"/api/v1/items/{note}/pin", json={}, headers=reader).status_code == 403
    assert client.get("/api/v1/pins", headers=reader).status_code == 200
    assert _pinned(client) == []


def _today_pinned(client: TestClient) -> list[str]:  # noqa: F811
    return [n["title"] for n in client.get("/api/v1/today/view", headers=H).json()["pinned_notes"]]


def test_today_lists_pinned_notes_most_recent_first(client: TestClient) -> None:  # noqa: F811
    assert _today_pinned(client) == []
    first, second = _note(client, "First"), _note(client, "Second")
    client.post(f"/api/v1/items/{first}/pin", json={}, headers=H)
    client.post(f"/api/v1/items/{second}/pin", json={}, headers=H)
    assert _today_pinned(client) == ["Second", "First"]


def test_today_leaves_out_pinned_notes_that_were_archived(client: TestClient) -> None:  # noqa: F811
    note = _note(client, "Gone")
    client.post(f"/api/v1/items/{note}/pin", json={}, headers=H)
    client.patch(f"/api/v1/items/{note}", json={"archived": True}, headers=H)
    assert _today_pinned(client) == []
