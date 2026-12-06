"""The two reads the record pages need: every project's types, and one record with its context."""

from __future__ import annotations

from typing import Any

from veloce import TestClient

from tests.records_shapes import job_types
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient, name: str) -> str:  # noqa: F811
    return str(
        client.post(
            "/api/v1/projects/manage", json={"action": "create", "name": name}, headers=H
        ).json()["id"]
    )


def _define(client: TestClient, project: str, *names: str) -> None:  # noqa: F811
    for name in names:
        body = {"project_id": project, "definition": job_types("enforce")[name].to_json()}  # type: ignore[arg-type]
        assert (
            client.post(
                "/api/v1/record-types/manage", json={"action": "define", **body}, headers=H
            ).status_code
            == 200
        )


def _write(client: TestClient, project: str, type_name: str, values: dict, **extra: Any) -> str:  # noqa: F811
    body = {"project_id": project, "type_name": type_name, "values": values, **extra}
    response = client.post("/api/v1/records", json=body, headers=H)
    assert response.status_code == (201 if response.json().get("created") else 200), response.text
    return str(response.json()["record"]["id"])


def test_the_overview_lists_only_projects_that_have_record_types(client: TestClient) -> None:  # noqa: F811
    jobs = _project(client, "Jobs")
    _project(client, "Empty")
    _define(client, jobs, "Company", "Contact", "Job")
    _write(client, jobs, "Company", {"name": "Google"})
    overview = client.get("/api/v1/record-types/overview", headers=H).json()
    assert [p["name"] for p in overview["projects"]] == ["Jobs"]
    project = overview["projects"][0]
    assert project["id"] == jobs
    types = {t["name"]: t for t in project["types"]}
    assert set(types) == {"Company", "Contact", "Job"}
    assert types["Company"]["records"] == 1 and types["Job"]["points_to"] == ["Company", "Contact"]
    assert all(t["mode"] == "enforce" for t in types.values())


def test_the_overview_is_empty_before_any_type_exists(client: TestClient) -> None:  # noqa: F811
    _project(client, "Nothing")
    assert client.get("/api/v1/record-types/overview", headers=H).json() == {"projects": []}


def _job_world(client: TestClient) -> dict[str, str]:  # noqa: F811
    project = _project(client, "Jobs")
    _define(client, project, "Company", "Contact", "Job")
    company = _write(client, project, "Company", {"name": "Google", "website": "g.co"})
    contact = _write(client, project, "Contact", {"name": "Priya", "company": company})
    job = _write(
        client,
        project,
        "Job",
        {"title": "Backend Engineer", "company": company, "contacts": [contact]},
    )
    note = client.post("/api/v1/items", json={"title": "Interview notes"}, headers=H).json()["id"]
    client.post(f"/api/v1/records/{company}/links", json={"item_id": note}, headers=H)
    return {"project": project, "company": company, "contact": contact, "job": job, "note": note}


def test_a_record_page_carries_the_record_its_type_and_its_context(client: TestClient) -> None:  # noqa: F811
    world = _job_world(client)
    page = client.get(f"/api/v1/records/{world['job']}", headers=H).json()
    assert page["id"] == world["job"] and page["project"] == {
        "id": world["project"],
        "name": "Jobs",
    }
    assert page["type"]["name"] == "Job" and page["type"]["mode"] == "enforce"
    assert page["type"]["key_fields"] == ["company", "title"]
    assert page["title"] == "Backend Engineer"
    assert page["record"]["title"] == "Backend Engineer" and page["record"]["status"] == "applied"
    refs = page["references"]
    assert refs["company"] == [{"id": world["company"], "title": "Google", "type": "Company"}]
    assert refs["contacts"][0]["title"] == "Priya"
    assert page["violations"] == [] and page["links"] == []


def test_a_record_page_lists_what_points_at_it_and_the_notes_linked_to_it(
    client: TestClient,  # noqa: F811
) -> None:
    world = _job_world(client)
    page = client.get(f"/api/v1/records/{world['company']}", headers=H).json()
    groups = {(g["type"], g["field"]): g for g in page["referenced_by"]}
    assert set(groups) == {("Contact", "company"), ("Job", "company")}
    job_group = groups[("Job", "company")]
    assert job_group["count"] == 1
    assert job_group["items"] == [{"id": world["job"], "title": "Backend Engineer"}]
    assert page["links"] == [
        {"item_id": world["note"], "title": "Interview notes", "link_type": "related_to"}
    ]


def test_a_record_page_shows_what_the_record_breaks(client: TestClient) -> None:  # noqa: F811
    project = _project(client, "Loose")
    definition = {
        "name": "Loose",
        "purpose": "",
        "mode": "report",
        "fields": [{"name": "n", "kind": "number", "minimum": 0}],
    }
    client.post(
        "/api/v1/record-types/manage",
        json={"action": "define", "project_id": project, "definition": definition},
        headers=H,
    )
    bad = _write(client, project, "Loose", {"n": -1})
    page = client.get(f"/api/v1/records/{bad}", headers=H).json()
    assert [v["rule"] for v in page["violations"]] == ["minimum"]


def test_an_unknown_record_is_a_404(client: TestClient) -> None:  # noqa: F811
    assert client.get("/api/v1/records/nope", headers=H).status_code == 404
