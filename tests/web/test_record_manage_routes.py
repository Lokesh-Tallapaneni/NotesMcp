"""Record types and records are changed through two HTTP-only ``manage`` routes.

``POST /record-types/manage`` takes ``action`` define, edit, mode or archive; ``POST
/records/manage`` takes ``action`` archive, restore or delete. The six routes they replace are gone.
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

REMOVED = [
    ("post", "/api/v1/record-types"),
    ("post", "/api/v1/record-types/some-id"),
    ("post", "/api/v1/record-types/some-id/mode"),
    ("post", "/api/v1/record-types/some-id/archive"),
    ("post", "/api/v1/records/some-id/archive"),
    ("post", "/api/v1/records/some-id/delete"),
]


def _project(client: TestClient) -> str:  # noqa: F811
    return str(
        client.post(
            "/api/v1/projects/manage", json={"action": "create", "name": "Jobs"}, headers=H
        ).json()["id"]
    )


def _types(client: TestClient, **body: Any):  # noqa: F811
    return client.post("/api/v1/record-types/manage", json=body, headers=H)


def _records(client: TestClient, **body: Any):  # noqa: F811
    return client.post("/api/v1/records/manage", json=body, headers=H)


def _define(client: TestClient, project: str, name: str = "Company") -> dict[str, Any]:  # noqa: F811
    r = _types(
        client,
        action="define",
        project_id=project,
        definition=job_types("enforce")[name].to_json(),  # type: ignore[arg-type]
    )
    assert r.status_code == 200, r.text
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


@pytest.mark.parametrize(("method", "url"), REMOVED, ids=lambda v: str(v))
def test_the_single_purpose_routes_are_gone(client: TestClient, method: str, url: str) -> None:  # noqa: F811
    project = _project(client)
    row = _define(client, project)
    record = _company(client, project)
    path = url.replace("some-id", record if url.startswith("/api/v1/records/") else row["id"])
    r = getattr(client, method)(path, json={"definition": {}}, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_one_route_defines_edits_switches_mode_and_archives_a_type(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    row = _define(client, project)
    edited = job_types("enforce")["Company"].to_json()
    edited["fields"].append({"name": "tier", "kind": "text", "required": False})
    r = _types(client, action="edit", type_id=row["id"], definition=edited)
    assert r.status_code == 200 and r.json()["version"] == 2
    r = _types(client, action="mode", type_id=row["id"], mode="report")
    assert r.status_code == 200 and r.json()["mode"] == "report"
    assert _types(client, action="mode", type_id=row["id"], mode="loud").status_code == 422
    assert _types(client, action="archive", type_id=row["id"]).json() == {"ok": True}


def test_a_breaking_edit_still_needs_confirmation(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    row = _define(client, project)
    _company(client, project)
    edited = job_types("enforce")["Company"].to_json()
    edited["fields"].append({"name": "tier", "kind": "text", "required": True})
    edited["mode"] = "report"
    refused = _types(client, action="edit", type_id=row["id"], definition=edited)
    assert refused.status_code == 409 and "1 record" in refused.json()["message"]
    ok = _types(client, action="edit", type_id=row["id"], definition=edited, confirm_breaking=True)
    assert ok.status_code == 200 and ok.json()["version"] == 2


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"action": "define", "definition": {}}, "project_id"),
        ({"action": "define", "project_id": "p"}, "definition"),
        ({"action": "edit", "definition": {}}, "type_id"),
        ({"action": "edit", "type_id": "t"}, "definition"),
        ({"action": "mode", "type_id": "t"}, "mode"),
        ({"action": "mode", "mode": "report"}, "type_id"),
        ({"action": "archive"}, "type_id"),
    ],
    ids=lambda v: str(v),
)
def test_a_missing_field_for_the_action_is_a_422_naming_it(
    client: TestClient,  # noqa: F811
    body: dict[str, Any],
    field: str,
) -> None:
    r = _types(client, **body)
    assert r.status_code == 422 and field in r.text, (r.status_code, r.text[:200])


def test_an_unknown_type_action_is_a_422(client: TestClient) -> None:  # noqa: F811
    assert _types(client, action="rename", type_id="t").status_code == 422


def test_defining_needs_the_write_scope(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="v", scope="read")).token
    r = client.post(
        "/api/v1/record-types/manage",
        json={
            "action": "define",
            "project_id": project,
            "definition": job_types()["Company"].to_json(),
        },
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403


def test_one_route_archives_restores_and_deletes_a_record(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    _define(client, project)
    record = _company(client, project)
    assert _records(client, action="archive", record_id=record).json() == {"ok": True}
    assert _total(client, project) == 0 and _total(client, project, include_archived=True) == 1
    assert _records(client, action="restore", record_id=record).json() == {"ok": True}
    assert _total(client, project) == 1
    assert _records(client, action="delete", record_id=record).json() == {"ok": True}
    assert _total(client, project, include_archived=True) == 0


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
    blocked = _records(client, action="delete", record_id=company)
    assert blocked.status_code == 409 and job in blocked.json()["message"]


@pytest.mark.parametrize(
    "body", [{"action": "delete"}, {"record_id": "r"}, {"action": "purge", "record_id": "r"}]
)
def test_a_record_change_needs_an_action_and_a_record(client: TestClient, body: dict) -> None:  # noqa: F811
    assert _records(client, **body).status_code == 422
