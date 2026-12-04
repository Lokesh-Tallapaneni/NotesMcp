"""One item model: a write adds `warnings` to the item, a list row never carries the key."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def test_there_is_no_separate_write_model(client) -> None:  # noqa: F811
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    assert "ItemWriteResponse" not in schemas


def test_a_write_names_its_warnings_and_a_list_row_does_not(client: TestClient) -> None:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "A [[Nowhere]]"}, headers=H).json()
    assert made["warnings"] == []
    patched = client.patch(f"/api/v1/items/{made['id']}", json={"body": "x [[Nope]]"}, headers=H)
    assert patched.json()["warnings"]
    row = client.get("/api/v1/queries/find-items", headers=H).json()["items"][0]
    assert "warnings" not in row
    hit = client.get("/api/v1/queries/find-items?text=A", headers=H).json()
    assert all("warnings" not in r for r in hit["items"])
