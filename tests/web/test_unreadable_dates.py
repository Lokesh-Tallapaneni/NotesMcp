"""A date the server cannot read is a 422 naming the field, never a 500."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
FILTERS = ["due_before", "due_after", "updated_before", "created_after", "done_after"]


def _task(client: TestClient) -> str:  # noqa: F811
    return str(
        client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()["id"]
    )


def test_set_due_with_an_unreadable_date_is_refused_and_leaves_the_item_alone(
    client: TestClient,  # noqa: F811
) -> None:
    item = _task(client)
    response = client.post(
        "/api/v1/items/set-due", json={"item_id": item, "due": "not a date"}, headers=H
    )
    assert response.status_code == 422
    view = client.get(f"/api/v1/items/{item}/view", headers=H).json()
    assert view.get("item", view)["due_at"] is None


def test_set_due_with_a_readable_date_or_none_still_works(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    ok = client.post(
        "/api/v1/items/set-due", json={"item_id": item, "due": "2026-11-20"}, headers=H
    )
    assert ok.status_code == 200
    assert ok.json()["due_at"] is not None
    cleared = client.post("/api/v1/items/set-due", json={"item_id": item, "due": None}, headers=H)
    assert cleared.json()["due_at"] is None


@pytest.mark.parametrize("name", FILTERS)
def test_find_items_refuses_an_unreadable_date_filter(client: TestClient, name: str) -> None:  # noqa: F811
    response = client.get("/api/v1/queries/find-items", params={name: "garbage"}, headers=H)
    assert response.status_code == 422


@pytest.mark.parametrize("name", FILTERS)
def test_find_items_accepts_a_readable_date_filter(client: TestClient, name: str) -> None:  # noqa: F811
    response = client.get("/api/v1/queries/find-items", params={name: "2026-11-20"}, headers=H)
    assert response.status_code == 200


@pytest.mark.parametrize("name", ["due_before", "due_after"])
def test_a_bulk_query_refuses_an_unreadable_date(client: TestClient, name: str) -> None:  # noqa: F811
    _task(client)
    body = {"action": "archive", "query": {name: "garbage"}}
    assert client.post("/api/v1/bulk/apply", json=body, headers=H).status_code == 422
