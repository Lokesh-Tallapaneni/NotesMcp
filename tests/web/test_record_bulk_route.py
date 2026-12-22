"""POST /records/bulk: one action on many records, over HTTP."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
LEAD = {
    "name": "Lead",
    "purpose": "leads",
    "fields": [
        {"name": "name", "kind": "text", "required": True},
        {"name": "stage", "kind": "enum", "options": ["new", "won"]},
    ],
    "key_fields": ["name"],
    "mode": "enforce",
}


def _leads(client: TestClient, *names: str) -> tuple[str, list[str]]:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "Sales"}, headers=H).json()["id"]
    client.post("/api/v1/record-types", json={"project_id": project, "definition": LEAD}, headers=H)
    ids = [
        client.post(
            "/api/v1/records",
            json={"project_id": project, "type_name": "Lead", "values": {"name": n}},
            headers=H,
        ).json()["record"]["id"]
        for n in names
    ]
    return project, ids


def test_set_field_by_ids_answers_a_result_per_record(client: TestClient) -> None:  # noqa: F811
    project, ids = _leads(client, "Acme", "Beta")
    r = client.post(
        "/api/v1/records/bulk",
        json={
            "project_id": project,
            "type_name": "Lead",
            "action": "set_field",
            "ids": [*ids, "nope"],
            "field": "stage",
            "value": "won",
        },
        headers=H,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["matched"], body["applied"], body["skipped"]) == (3, 2, 1)
    assert body["results"][0] == {
        "id": ids[0],
        "source": "",
        "ok": True,
        "error": None,
        "previous": {"stage": None},
    }
    assert body["results"][2]["error"]["code"] == "not_found"


def test_a_refused_value_names_its_rule_in_details(client: TestClient) -> None:  # noqa: F811
    project, ids = _leads(client, "Acme")
    r = client.post(
        "/api/v1/records/bulk",
        json={
            "project_id": project,
            "type_name": "Lead",
            "action": "set_field",
            "ids": ids,
            "field": "stage",
            "value": "lost",
        },
        headers=H,
    )
    error = r.json()["results"][0]["error"]
    assert error["code"] == "record_invalid" and error["details"]["errors"][0]["path"] == "stage"


def test_a_repeat_with_the_same_key_answers_the_first_result(client: TestClient) -> None:  # noqa: F811
    project, ids = _leads(client, "Acme")
    body = {
        "project_id": project,
        "type_name": "Lead",
        "action": "archive",
        "filters": [],
        "idempotency_key": "bulk-1",
    }
    first = client.post("/api/v1/records/bulk", json=body, headers=H).json()
    one = {"project_id": project, "type_name": "Lead", "record_id": ids[0], "archived": False}
    client.post("/api/v1/records", json=one, headers=H)
    again = client.post("/api/v1/records/bulk", json=body, headers=H).json()
    assert again == first
    shown = client.post(
        "/api/v1/records/find",
        json={"project_id": project, "type_name": "Lead"},
        headers=H,
    )
    assert shown.json()["total"] == 1


def test_an_unknown_action_is_a_422(client: TestClient) -> None:  # noqa: F811
    project, ids = _leads(client, "Acme")
    r = client.post(
        "/api/v1/records/bulk",
        json={"project_id": project, "type_name": "Lead", "action": "explode", "ids": ids},
        headers=H,
    )
    assert r.status_code == 422


def test_archive_with_an_old_version_is_a_409_and_changes_nothing(client: TestClient) -> None:  # noqa: F811
    project, ids = _leads(client, "Acme")
    r = client.post(
        "/api/v1/records",
        json={
            "project_id": project,
            "type_name": "Lead",
            "record_id": ids[0],
            "archived": True,
            "expected_updated_at": "2000-01-01T00:00:00+00:00",
        },
        headers=H,
    )
    assert r.status_code == 409
    assert client.get(f"/api/v1/records/{ids[0]}", headers=H).json()["record"]["archived"] is False
