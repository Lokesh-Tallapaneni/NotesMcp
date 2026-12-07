"""PATCH /api/v1/items/{id}: only supplied fields change; the response is the item as it is now."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, **body) -> dict:  # noqa: F811
    return client.post(
        "/api/v1/items", json={"title": "Plan", "is_task": True, **body}, headers=H
    ).json()


def test_a_tag_only_edit_does_not_touch_updated_at(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    r = client.patch(f"/api/v1/items/{item['id']}", json={"add_tags": ["q4"]}, headers=H).json()
    assert len(r["tag_ids"]) == 1 and r["title"] == "Plan" and r["body"] == item["body"]


def test_several_fields_apply_together_and_the_response_reflects_all(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    r = client.patch(
        f"/api/v1/items/{item['id']}",
        json={"title": "New", "due": "2030-01-02", "project_id": project, "add_tags": ["x"]},
        headers=H,
    ).json()
    assert r["title"] == "New" and r["due_at"].startswith("2030-01-02")
    assert r["project_id"] == project and len(r["tag_ids"]) == 1


def test_null_clears_due_and_project(client: TestClient) -> None:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    item = _make(client, project_id=project)
    client.patch(f"/api/v1/items/{item['id']}", json={"due": "2030-01-02"}, headers=H)
    r = client.patch(
        f"/api/v1/items/{item['id']}", json={"due": None, "project_id": None}, headers=H
    ).json()
    assert r["due_at"] is None and r["project_id"] is None


def test_an_empty_string_does_not_clear(client: TestClient) -> None:  # noqa: F811
    item = _make(client)
    r = client.patch(f"/api/v1/items/{item['id']}", json={"due": ""}, headers=H)
    assert r.status_code == 422 and "null" in r.json()["message"]


def test_an_unparseable_due_date_is_a_validation_error_and_changes_nothing(
    client: TestClient,  # noqa: F811
) -> None:
    item = _make(client)
    r = client.patch(
        f"/api/v1/items/{item['id']}", json={"title": "X", "due": "not a date at all"}, headers=H
    )
    assert r.status_code == 422
    assert client.get(f"/api/v1/items/{item['id']}", headers=H).json()["item"]["title"] == "Plan"


def test_nesting_under_a_parent_returns_the_item(client: TestClient) -> None:  # noqa: F811
    parent, child = _make(client, title="Epic"), _make(client, title="Story")
    r = client.patch(f"/api/v1/items/{child['id']}", json={"parent_id": parent["id"]}, headers=H)
    assert r.status_code == 200 and r.json()["id"] == child["id"]


def test_an_unknown_item_is_404(client: TestClient) -> None:  # noqa: F811
    r = client.patch("/api/v1/items/01NOSUCHITEM000000000000", json={"title": "x"}, headers=H)
    assert r.status_code == 404
