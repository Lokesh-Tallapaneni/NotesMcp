"""A query or body key that repeats a path parameter must agree with the path (API-018)."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _item(client: TestClient, title: str) -> str:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H)
    return str(made.json()["id"])


def test_a_query_naming_another_item_is_refused(client: TestClient) -> None:  # noqa: F811
    a, b = _item(client, "A"), _item(client, "B")
    refused = client.get(f"/api/v1/items/{a}/comments?item_id={b}", headers=H)
    assert refused.status_code == 422 and refused.json()["details"]["field"] == "item_id"
    same = client.get(f"/api/v1/items/{a}/comments?item_id={a}", headers=H)
    assert same.status_code == 200, same.text


def test_a_body_naming_another_item_is_refused_and_nothing_changes(
    client: TestClient,  # noqa: F811
) -> None:
    a, b = _item(client, "A"), _item(client, "B")
    refused = client.patch(f"/api/v1/items/{a}", json={"item_id": b, "title": "X"}, headers=H)
    assert refused.status_code == 422 and refused.json()["details"]["field"] == "item_id"
    assert client.get(f"/api/v1/items/{a}", headers=H).json()["item"]["title"] == "A"
    same = client.patch(f"/api/v1/items/{a}", json={"item_id": a, "title": "X"}, headers=H)
    assert same.status_code == 200, same.text
    assert same.json()["title"] == "X"
