"""The saved-view routes name the page a view belongs to."""

from __future__ import annotations

from veloce import TestClient

H = {"X-Requested-With": "NotesMCP"}
LEAD = {
    "name": "Lead",
    "purpose": "leads",
    "fields": [
        {"name": "name", "kind": "text", "required": True},
        {"name": "amount", "kind": "number"},
    ],
}


def test_a_list_without_a_page_is_refused(client: TestClient) -> None:
    assert client.get("/api/v1/saved-views", headers=H).status_code == 422
    assert client.get("/api/v1/saved-views?scope=everything", headers=H).status_code == 422


def test_a_record_type_keeps_its_own_views(client: TestClient) -> None:
    project = client.post("/api/v1/projects", json={"name": "Sales"}, headers=H).json()["id"]
    made = client.post(
        "/api/v1/record-types", json={"project_id": project, "definition": LEAD}, headers=H
    )
    scope = "record_type:" + made.json()["id"]
    state = {"sort": "amount:desc", "filters": [{"field": "amount", "op": "gt", "value": "5"}]}
    saved = client.post(
        "/api/v1/saved-views", json={"scope": scope, "name": "Big", "state": state}, headers=H
    )
    assert saved.status_code == 201, saved.text
    listed = client.get(f"/api/v1/saved-views?scope={scope}", headers=H).json()["items"]
    assert [(v["name"], v["scope"], v["state"], v["dropped"]) for v in listed] == [
        ("Big", scope, state, [])
    ]
    tasks = client.get("/api/v1/saved-views?scope=tasks", headers=H).json()["items"]
    assert tasks == []


def test_a_view_of_an_unknown_type_is_not_found(client: TestClient) -> None:
    response = client.post(
        "/api/v1/saved-views",
        json={"scope": "record_type:nope", "name": "V", "state": {}},
        headers=H,
    )
    assert response.status_code == 404
