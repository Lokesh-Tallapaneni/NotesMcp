"""Record types and records are resources.

A type is defined with ``POST /record-types`` and changed with ``PATCH /record-types/{id}``: a
replaced definition (sent alone), or a switch between report and enforce and archiving. A record is
archived, restored and deleted under ``/records/{id}``. The ``manage`` routes are gone.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.records_shapes import job_types
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient) -> str:  # noqa: F811
    return str(client.post("/api/v1/projects", json={"name": "Jobs"}, headers=H).json()["id"])


def _define(client: TestClient, project: str, name: str = "Company") -> dict[str, Any]:  # noqa: F811
    body = {"project_id": project, "definition": job_types("enforce")[name].to_json()}
    r = client.post("/api/v1/record-types", json=body, headers=H)
    assert r.status_code == 201, r.text
    return dict(r.json())


def _company(client: TestClient, project: str, name: str = "Google") -> str:  # noqa: F811
    r = client.post(
        "/api/v1/records",
        json={"project_id": project, "type_name": "Company", "values": {"name": name}},
        headers=H,
    )
    return str(r.json()["record"]["id"])


def _total(client: TestClient, project: str, **extra: Any) -> int:  # noqa: F811
    body = {"project_id": project, "type_name": "Company", **extra}
    return int(client.post("/api/v1/records/find", json=body, headers=H).json()["total"])


@pytest.mark.parametrize("path", ["/api/v1/record-types/manage", "/api/v1/records/manage"])
def test_the_manage_routes_are_gone(client: TestClient, path: str) -> None:  # noqa: F811
    r = client.post(path, json={"action": "archive"}, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_a_type_is_defined_replaced_switched_and_archived(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    row = _define(client, project)
    url = f"/api/v1/record-types/{row['id']}"
    edited = job_types("enforce")["Company"].to_json()
    edited["fields"].append({"name": "tier", "kind": "text", "required": False})
    r = client.patch(url, json={"definition": edited}, headers=H)
    assert r.status_code == 200 and r.json()["version"] == 2
    r = client.patch(url, json={"mode": "report"}, headers=H)
    assert r.status_code == 200 and r.json()["mode"] == "report"
    assert client.patch(url, json={"mode": "loud"}, headers=H).status_code == 422
    # Archiving is a field of the type's update, as for items and projects.
    archived = client.patch(url, json={"archived": True}, headers=H)
    assert archived.status_code == 200 and archived.json()["archived"] is True
    restored = client.patch(url, json={"archived": False}, headers=H)
    assert restored.status_code == 200 and restored.json()["archived"] is False
    assert client.patch(url, json={}, headers=H).status_code == 422
    for gone in ("archive", "restore"):
        assert client.post(f"{url}/{gone}", headers=H).status_code in (404, 405)


def test_a_breaking_edit_still_needs_confirmation(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    row = _define(client, project)
    _company(client, project)
    edited = job_types("enforce")["Company"].to_json()
    edited["fields"].append({"name": "tier", "kind": "text", "required": True})
    edited["mode"] = "report"
    url = f"/api/v1/record-types/{row['id']}"
    refused = client.patch(url, json={"definition": edited}, headers=H)
    assert refused.status_code == 409 and "1 record" in refused.json()["message"]
    ok = client.patch(url, json={"definition": edited, "confirm_breaking": True}, headers=H)
    assert ok.status_code == 200 and ok.json()["version"] == 2


def test_a_rename_a_removal_and_a_stale_version_over_http(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    row = _define(client, project)
    _company(client, project)
    url = f"/api/v1/record-types/{row['id']}"
    renamed = job_types("enforce")["Company"].to_json()
    for field in renamed["fields"]:
        if field["name"] == "name":
            field["name"] = "legal_name"
    for part in ("key_fields", "summary_fields"):
        renamed[part] = ["legal_name" if n == "name" else n for n in renamed.get(part, [])]
    body = {"definition": renamed, "renames": {"name": "legal_name"}, "expected_version": 1}
    ok = client.patch(url, json=body, headers=H)
    assert ok.status_code == 200 and ok.json()["version"] == 2
    stale = client.patch(url, json=body, headers=H)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_write"
    renamed["fields"] = [{"name": "note", "kind": "text"}]
    renamed["key_fields"] = renamed["summary_fields"] = []
    asked = client.patch(url, json={"definition": renamed}, headers=H)
    assert asked.status_code == 409 and asked.json()["code"] == "confirm_required"
    assert {"field": "legal_name", "records": 1} in asked.json()["details"]["removed"]
    kept = client.patch(url, json={"definition": renamed, "removed_values": "keep"}, headers=H)
    assert kept.status_code == 200 and kept.json()["version"] == 3
    wrong = client.patch(url, json={"mode": "report", "removed_values": "keep"}, headers=H)
    assert wrong.status_code == 422


@pytest.mark.parametrize(
    ("method", "path", "body", "field"),
    [
        ("post", "/api/v1/record-types", {"definition": {}}, "project_id"),
        ("post", "/api/v1/record-types", {"project_id": "p"}, "definition"),
        ("patch", "/api/v1/record-types/t", {"definition": {}, "mode": "report"}, "definition"),
        ("patch", "/api/v1/record-types/t", {}, "mode"),
    ],
    ids=lambda v: str(v),
)
def test_a_missing_field_is_a_422_naming_it(
    client: TestClient,  # noqa: F811
    method: str,
    path: str,
    body: dict[str, Any],
    field: str,
) -> None:
    r = getattr(client, method)(path, json=body, headers=H)
    assert r.status_code == 422 and field in r.text, (r.status_code, r.text[:200])


def test_a_type_is_no_longer_replaced_with_put(client: TestClient) -> None:  # noqa: F811
    r = client.put("/api/v1/record-types/t", json={"definition": {}}, headers=H)
    assert r.status_code == 405


def test_an_unknown_type_is_a_404(client: TestClient) -> None:  # noqa: F811
    assert (
        client.patch("/api/v1/record-types/nope", json={"archived": True}, headers=H).status_code
        == 404
    )


def test_defining_needs_the_write_scope(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="v", scope="read")).token
    r = client.post(
        "/api/v1/record-types",
        json={"project_id": project, "definition": job_types()["Company"].to_json()},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403


def test_a_record_is_archived_restored_and_deleted(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    _define(client, project)
    record = _company(client, project)
    # Archiving one record is a field of write_record, its update.
    body = {"project_id": project, "type_name": "Company", "record_id": record}
    archived = client.post("/api/v1/records", json={**body, "archived": True}, headers=H)
    assert archived.status_code == 200 and archived.json()["record"]["archived"] is True
    assert archived.json()["record"]["name"] == "Google" and archived.headers["etag"]
    assert archived.json()["created"] is False
    assert _total(client, project) == 0 and _total(client, project, include_archived=True) == 1
    restored = client.post("/api/v1/records", json={**body, "archived": False}, headers=H)
    assert restored.status_code == 200 and restored.json()["record"]["archived"] is False
    for gone in ("archive", "restore"):
        assert client.post(f"/api/v1/records/{record}/{gone}", headers=H).status_code in (404, 405)
    assert _total(client, project) == 1
    gone = client.delete(f"/api/v1/records/{record}", headers=H)
    assert gone.status_code == 204 and gone.content == b""
    assert _total(client, project, include_archived=True) == 0
    assert client.delete(f"/api/v1/records/{record}", headers=H).status_code == 404


def test_a_referenced_record_is_not_deleted(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    for name in ("Company", "Contact", "Job"):
        _define(client, project, name)
    company = _company(client, project)
    job = client.post(
        "/api/v1/records",
        json={
            "project_id": project,
            "type_name": "Job",
            "values": {"title": "t", "company": company},
        },
        headers=H,
    ).json()["record"]["id"]
    blocked = client.delete(f"/api/v1/records/{company}", headers=H)
    assert blocked.status_code == 409 and "Job 't'" in blocked.json()["message"]
    assert [r["id"] for r in blocked.json()["details"]["referrers"]] == [job]
