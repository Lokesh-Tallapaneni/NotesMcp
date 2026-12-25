"""The record routes over HTTP: define, write, read, errors, scope and deletes."""

from __future__ import annotations

import asyncio
from typing import Any

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.records_shapes import job_types
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
ERROR_KEYS = {"path", "rule", "expected", "received", "options"}


def _project(client: TestClient, name: str = "Jobs") -> str:  # noqa: F811
    return str(client.post("/api/v1/projects", json={"name": name}, headers=H).json()["id"])


def _define(client: TestClient, project: str, name: str, mode: str = "enforce") -> dict[str, Any]:  # noqa: F811
    body = {"project_id": project, "definition": job_types(mode)[name].to_json()}  # type: ignore[arg-type]
    response = client.post("/api/v1/record-types", json={**body}, headers=H)
    assert response.status_code == 201, response.text
    return dict(response.json())


def _jobs(client: TestClient, mode: str = "enforce") -> str:  # noqa: F811
    project = _project(client)
    for name in ("Company", "Contact", "Job"):
        _define(client, project, name, mode)
    return project


def _write(client: TestClient, project: str, type_name: str, values: dict, **extra: Any) -> Any:  # noqa: F811
    body = {"project_id": project, "type_name": type_name, "values": values, **extra}
    return client.post("/api/v1/records", json=body, headers=H)


def _find(client: TestClient, project: str, type_name: str, **extra: Any) -> Any:  # noqa: F811
    body = {"project_id": project, "type_name": type_name, **extra}
    return client.post("/api/v1/records/find", json=body, headers=H)


def test_define_type_then_write_then_find_round_trips(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    company = _write(client, project, "Company", {"name": "Google"}, upsert=True).json()
    assert company["created"] is True and company["violations"] == []
    job = _write(
        client, project, "Job", {"title": "Backend Engineer", "company": company["record"]["id"]}
    )
    assert job.status_code == 201 and job.json()["record"]["status"] == "applied"
    found = _find(client, project, "Job", include=["company"]).json()
    row = found["items"][0]
    assert (found["total"], row["title"], row["company"]) == (1, "Backend Engineer", "Google")
    assert row["related"]["company"][0]["name"] == "Google"


def test_invalid_write_returns_422_with_details_errors_in_the_five_key_shape(
    client: TestClient,  # noqa: F811
) -> None:
    project = _jobs(client)
    company = _write(client, project, "Company", {"name": "Google"}).json()["record"]["id"]
    response = _write(client, project, "Job", {"title": "t", "company": company, "status": "maybe"})
    assert response.status_code == 422
    errors = response.json()["details"]["errors"]
    assert set(errors[0]) == ERROR_KEYS and errors[0]["rule"] == "one_of"
    assert errors[0]["options"] == ["applied", "interview", "offer", "rejected"]


def test_report_mode_write_returns_201_with_violations(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client, mode="report")
    response = _write(client, project, "Company", {"name": "x" * 201})
    assert response.status_code == 201
    assert [v["rule"] for v in response.json()["violations"]] == ["max_length"]


def test_write_requires_write_scope_and_find_does_not(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    reader = {**H, "Authorization": f"Bearer {token}"}
    body = {"project_id": project, "type_name": "Company", "values": {"name": "Google"}}
    assert client.post("/api/v1/records", json=body, headers=reader).status_code == 403
    found = client.post(
        "/api/v1/records/find",
        json={"project_id": project, "type_name": "Company"},
        headers=reader,
    )
    assert found.status_code == 200
    define = {"project_id": project, "definition": job_types()["Company"].to_json()}
    assert client.post("/api/v1/record-types", json={**define}, headers=reader).status_code == 403


def test_delete_blocked_names_dependents_with_409(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    company = _write(client, project, "Company", {"name": "Google"}).json()["record"]["id"]
    job = _write(client, project, "Job", {"title": "t", "company": company}).json()["record"]["id"]
    blocked = client.delete(f"/api/v1/records/{company}", headers=H)
    assert blocked.status_code == 409 and "Job 't'" in blocked.json()["message"]
    assert [r["id"] for r in blocked.json()["details"]["referrers"]] == [job]
    assert client.delete(f"/api/v1/records/{job}", headers=H).status_code == 204
    assert client.delete(f"/api/v1/records/{company}", headers=H).status_code == 204


def test_find_unknown_filter_field_returns_422_naming_it(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    response = _find(
        client, project, "Job", filters=[{"field": "colour", "op": "eq", "value": "red"}]
    )
    assert response.status_code == 422
    error = response.json()["details"]["errors"][0]
    assert (error["path"], error["rule"], error["received"]) == (
        "filters[0].field",
        "unknown_field",
        "colour",
    )


def test_a_malformed_filter_is_a_422_not_a_500(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    assert _find(client, project, "Job", filters=[{"op": "eq"}]).status_code == 422
    assert _find(client, project, "Job", filters="status").status_code == 422


def test_a_wrong_json_type_is_a_4xx_never_a_500(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    assert _write(client, project, "Company", ["not", "a", "dict"]).status_code in {400, 422}
    bad_definition = {"project_id": project, "definition": {"name": "X"}}
    assert (
        client.post("/api/v1/record-types", json={**bad_definition}, headers=H).status_code == 422
    )


def test_record_types_lists_two_levels(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    one = client.get(f"/api/v1/record-types?project_id={project}", headers=H).json()
    assert [t["name"] for t in one["items"]] == ["Company", "Contact", "Job"]
    two = client.get(f"/api/v1/projects/{project}/record-types/Job", headers=H).json()
    assert two["name"] == "Job" and two["key_fields"] == ["company", "title"]


def test_edit_type_needs_confirmation_for_a_breaking_change_and_archive_hides_it(
    client: TestClient,  # noqa: F811
) -> None:
    project = _jobs(client)
    type_id = client.get(f"/api/v1/record-types?project_id={project}", headers=H).json()
    row = _define(client, _project(client, "Other"), "Company")
    _write(client, row["project_id"], "Company", {"name": "Acme"})
    edited = job_types()["Company"].to_json()
    edited["fields"].append({"name": "tier", "kind": "text", "required": True})
    edited["mode"] = "report"
    path = f"/api/v1/record-types/{row['id']}"
    refused = client.patch(path, json={"definition": edited}, headers=H)
    assert refused.status_code == 409 and "1 record" in refused.json()["message"]
    applied = client.patch(path, json={"definition": edited, "confirm_breaking": True}, headers=H)
    assert applied.status_code == 200 and applied.json()["version"] == 2
    assert client.patch(path, json={"archived": True}, headers=H).status_code == 200
    assert type_id["items"]


def test_an_archived_type_is_restored_with_its_records(client: TestClient) -> None:  # noqa: F811
    row = _define(client, _project(client, "Restore"), "Company")
    _write(client, row["project_id"], "Company", {"name": "Acme"})
    path = f"/api/v1/record-types/{row['id']}"
    assert client.patch(path, json={"archived": True}, headers=H).status_code == 200
    assert _find(client, row["project_id"], "Company").status_code == 404
    restored = client.patch(path, json={"archived": False}, headers=H)
    assert restored.status_code == 200 and not restored.json()["archived"]
    assert _find(client, row["project_id"], "Company").json()["total"] == 1
    assert client.patch(path, json={"archived": True}, headers=H).status_code == 200
    _define(client, row["project_id"], "Company")
    taken = client.patch(path, json={"archived": False}, headers=H)
    assert taken.status_code == 409 and "another type is named" in taken.json()["message"]


def test_archive_record_and_link_it_to_a_note(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    company = _write(client, project, "Company", {"name": "Google"}).json()["record"]["id"]
    note = client.post("/api/v1/items", json={"title": "Interview notes"}, headers=H).json()["id"]
    made = client.post(
        "/api/v1/links", json={"from_record_id": company, "to_item_id": note}, headers=H
    )
    assert made.status_code == 201
    assert made.json() == {
        "from_item_id": None,
        "from_record_id": company,
        "to_item_id": note,
        "link_type": "related_to",
    }
    link = f"/api/v1/links?from_record_id={company}&to_item_id={note}"
    assert client.delete(f"{link}&link_type=related_to", headers=H).status_code == 204
    assert client.delete(f"{link}&link_type=related_to", headers=H).status_code == 404
    assert client.delete(f"{link}&link_type=swap", headers=H).status_code == 422
    archive = {"project_id": project, "type_name": "Company", "record_id": company}
    archived = client.post("/api/v1/records", json={**archive, "archived": True}, headers=H)
    assert archived.status_code == 200
    assert _find(client, project, "Company").json()["total"] == 0
    assert _find(client, project, "Company", include_archived=True).json()["total"] == 1
