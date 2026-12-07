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
    found = client.get("/api/v1/queries/find-items", params={"pinned": "true"}, headers=H)
    return sorted(i["id"] for i in found.json()["items"])


def test_nothing_is_pinned_at_first(client: TestClient) -> None:  # noqa: F811
    assert _pinned(client) == []


def test_pinning_lists_the_item_and_unpinning_removes_it(client: TestClient) -> None:  # noqa: F811
    note = _note(client)
    pinned = client.patch(f"/api/v1/items/{note}", json={"pinned": True}, headers=H)
    assert pinned.json()["pinned"] is True
    assert _pinned(client) == [note]
    unpinned = client.patch(f"/api/v1/items/{note}", json={"pinned": False}, headers=H)
    assert unpinned.json()["pinned"] is False
    assert _pinned(client) == []


def test_pinning_twice_keeps_one_entry_and_unpinning_an_unpinned_item_is_fine(
    client: TestClient,  # noqa: F811
) -> None:
    note = _note(client)
    for _ in range(2):
        client.patch(f"/api/v1/items/{note}", json={"pinned": True}, headers=H)
    assert _pinned(client) == [note]
    other = _note(client, "Other")
    assert (
        client.patch(f"/api/v1/items/{other}", json={"pinned": False}, headers=H).status_code == 200
    )


def test_every_pinned_item_is_found_and_marked_pinned(client: TestClient) -> None:  # noqa: F811
    first, second, plain = _note(client, "A"), _note(client, "B"), _note(client, "C")
    client.patch(f"/api/v1/items/{first}", json={"pinned": True}, headers=H)
    client.patch(f"/api/v1/items/{second}", json={"pinned": True}, headers=H)
    assert _pinned(client) == sorted([first, second])
    everything = client.get("/api/v1/queries/find-items", headers=H).json()["items"]
    assert {i["id"]: i["pinned"] for i in everything} == {first: True, second: True, plain: False}


def test_pinning_an_unknown_item_is_404(client: TestClient) -> None:  # noqa: F811
    r = client.patch("/api/v1/items/01NOSUCHITEM000000000000", json={"pinned": True}, headers=H)
    assert r.status_code == 404 and _pinned(client) == []


def test_a_read_only_key_can_read_pins_but_not_change_them(client: TestClient) -> None:  # noqa: F811
    note = _note(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    reader = {**H, "Authorization": f"Bearer {token}"}
    assert (
        client.patch(f"/api/v1/items/{note}", json={"pinned": True}, headers=reader).status_code
        == 403
    )
    found = client.get("/api/v1/queries/find-items", params={"pinned": "true"}, headers=reader)
    assert found.status_code == 200
    assert _pinned(client) == []


def _today_pinned(client: TestClient) -> list[str]:  # noqa: F811
    return [n["title"] for n in client.get("/api/ui/today/view", headers=H).json()["pinned_notes"]]


def test_today_lists_pinned_notes_most_recent_first(client: TestClient) -> None:  # noqa: F811
    assert _today_pinned(client) == []
    first, second = _note(client, "First"), _note(client, "Second")
    client.patch(f"/api/v1/items/{first}", json={"pinned": True}, headers=H)
    client.patch(f"/api/v1/items/{second}", json={"pinned": True}, headers=H)
    assert _today_pinned(client) == ["Second", "First"]


def test_today_leaves_out_pinned_notes_that_were_archived(client: TestClient) -> None:  # noqa: F811
    note = _note(client, "Gone")
    client.patch(f"/api/v1/items/{note}", json={"pinned": True}, headers=H)
    client.patch(f"/api/v1/items/{note}", json={"archived": True}, headers=H)
    assert _today_pinned(client) == []
