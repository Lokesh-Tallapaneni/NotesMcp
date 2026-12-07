"""An archived item can still be opened by id (a link, an agent), but not found if unknown."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _archived(client: TestClient) -> str:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "Old", "body": "text"}, headers=H).json()[
        "id"
    ]
    client.patch(f"/api/v1/items/{made}", json={"archived": True}, headers=H)
    return str(made)


def test_get_item_works_for_an_archived_item(client: TestClient) -> None:  # noqa: F811
    item_id = _archived(client)
    r = client.get(f"/api/v1/items/{item_id}", headers=H)
    assert r.status_code == 200 and r.json()["item"]["title"] == "Old"


def test_the_item_page_view_works_for_an_archived_item(client: TestClient) -> None:  # noqa: F811
    item_id = _archived(client)
    r = client.get(f"/api/ui/items/{item_id}/view", headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["item"]["archived"] is True and body["relationships"]["children"] == []


def test_relationships_of_an_archived_item_are_empty_not_an_error(client: TestClient) -> None:  # noqa: F811
    item_id = _archived(client)
    r = client.get(f"/api/v1/items/{item_id}/relationships", headers=H)
    assert r.status_code == 200
    data = r.json()
    assert data["waits_on"] == [] and data["holds_up"] == [] and data["children"] == []


def test_an_unknown_id_is_still_not_found(client: TestClient) -> None:  # noqa: F811
    for path in ("", "/view", "/relationships"):
        r = client.get(f"/api/v1/items/01NOSUCHITEM000000000000{path}", headers=H)
        assert r.status_code == 404, path


def test_restoring_brings_the_relationships_back(client: TestClient) -> None:  # noqa: F811
    item_id = _archived(client)
    client.patch(f"/api/v1/items/{item_id}", json={"archived": False}, headers=H)
    r = client.get(f"/api/v1/items/{item_id}/relationships", headers=H)
    assert r.status_code == 200 and "waits_on" in r.json()


def test_item_detail_carries_the_item_only_once(client: TestClient) -> None:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "Once"}, headers=H).json()["id"]
    data = client.get(f"/api/v1/items/{made}", headers=H).json()
    assert data["item"]["id"] == made and data["item"]["title"] == "Once"
    assert "id" not in data and "title" not in data
