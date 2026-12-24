"""The evolve routes over HTTP: versions, violations, failures and the mode switch."""

from __future__ import annotations

import asyncio
from typing import Any

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _loose(mode: str) -> dict[str, Any]:
    return {
        "name": "Loose",
        "purpose": "",
        "mode": mode,
        "fields": [
            {"name": "n", "kind": "number", "minimum": 0},
            {"name": "tag", "kind": "text"},
        ],
    }


def _setup(client: TestClient, mode: str = "report") -> tuple[str, str]:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "Hist"}, headers=H).json()["id"]
    body = {"project_id": project, "definition": _loose(mode)}
    made = client.post("/api/v1/record-types", json={**body}, headers=H)
    assert made.status_code == 201, made.text
    return str(project), str(made.json()["id"])


def _write(client: TestClient, project: str, values: dict, **extra: Any) -> Any:  # noqa: F811
    body = {"project_id": project, "type_name": "Loose", "values": values, **extra}
    return client.post("/api/v1/records", json=body, headers=H)


def _get(client: TestClient, path: str, **params: Any) -> Any:  # noqa: F811
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/api/v1/record-history/{path}?{query}", headers=H)


def test_versions_list_every_save_newest_first(client: TestClient) -> None:  # noqa: F811
    project, type_id = _setup(client)
    edited = _loose("report")
    edited["fields"].append({"name": "note", "kind": "text"})
    client.patch(f"/api/v1/record-types/{type_id}", json={"definition": edited}, headers=H)
    versions = _get(client, "versions", project_id=project, type_name="Loose").json()["items"]
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["summary"] == "Added field note"


def test_violations_list_what_a_report_mode_write_broke(client: TestClient) -> None:  # noqa: F811
    project, _ = _setup(client)
    bad = _write(client, project, {"n": -1}).json()["record"]["id"]
    listed = _get(client, "violations", project_id=project, type_name="Loose").json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == bad
    assert listed["items"][0]["errors"][0]["rule"] == "minimum"
    by_rule = _get(client, "violations", project_id=project, type_name="Loose", rule="required")
    assert by_rule.json()["total"] == 0
    described = client.get(f"/api/v1/record-types?project_id={project}", headers=H).json()
    assert described["items"][0]["violations"] == 1


def test_a_rejected_write_is_logged_and_can_be_dismissed(client: TestClient) -> None:  # noqa: F811
    project, _ = _setup(client, "enforce")
    assert _write(client, project, {"n": -1}).status_code == 422
    log = _get(client, "failures", project_id=project).json()
    assert log["total"] == 1
    entry = log["items"][0]
    assert entry["payload"]["values"] == {"n": -1} and entry["errors"][0]["rule"] == "minimum"
    dismiss = client.delete(f"/api/v1/record-history/failures/{entry['id']}", headers=H)
    assert dismiss.status_code == 204
    assert _get(client, "failures", project_id=project).json()["total"] == 0
    again = client.delete(f"/api/v1/record-history/failures/{entry['id']}", headers=H)
    assert again.status_code == 404


def test_the_mode_switch_is_refused_while_records_break_the_type(client: TestClient) -> None:  # noqa: F811
    project, type_id = _setup(client)
    bad = _write(client, project, {"n": -1}).json()["record"]["id"]
    refused = client.patch(f"/api/v1/record-types/{type_id}", json={"mode": "enforce"}, headers=H)
    assert refused.status_code == 409 and "1 record" in refused.json()["message"]
    _write(client, project, {"n": 4}, record_id=bad)
    done = client.patch(f"/api/v1/record-types/{type_id}", json={"mode": "enforce"}, headers=H)
    assert done.status_code == 200 and done.json()["mode"] == "enforce"
    wrong = client.patch(f"/api/v1/record-types/{type_id}", json={"mode": "loud"}, headers=H)
    assert wrong.status_code == 422


def test_a_read_only_key_can_read_the_history_but_not_change_anything(
    client: TestClient,  # noqa: F811
) -> None:
    project, type_id = _setup(client, "enforce")
    _write(client, project, {"n": -1})
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="viewer", scope="read")).token
    reader = {**H, "Authorization": f"Bearer {token}"}
    failures = client.get(f"/api/v1/record-history/failures?project_id={project}", headers=reader)
    assert failures.status_code == 200
    entry = failures.json()["items"][0]["id"]
    dismiss = client.delete(f"/api/v1/record-history/failures/{entry}", headers=reader)
    assert dismiss.status_code == 403
    mode = client.patch(f"/api/v1/record-types/{type_id}", json={"mode": "report"}, headers=reader)
    assert mode.status_code == 403


def test_a_key_fenced_elsewhere_cannot_dismiss_a_projects_failures(client: TestClient) -> None:  # noqa: F811
    project, _ = _setup(client, "enforce")
    assert _write(client, project, {"n": -1}).status_code == 422
    entry = _get(client, "failures", project_id=project).json()["items"][0]["id"]
    other = client.post("/api/v1/projects", json={"name": "Other"}, headers=H).json()["id"]

    def key(projects: list[tuple[str, str]]) -> dict[str, str]:
        made = ak.mint(
            client.app.state.service.cache, label="fenced", scope="write", projects=projects
        )
        return {**H, "Authorization": f"Bearer {asyncio.run(made).token}"}

    outside = client.delete(
        f"/api/v1/record-history/failures/{entry}", headers=key([(other, "write")])
    )
    assert outside.status_code == 404  # the same answer as an id that never existed
    reader = client.delete(
        f"/api/v1/record-history/failures/{entry}", headers=key([(project, "read")])
    )
    assert (reader.status_code, reader.json()["code"]) == (403, "insufficient_scope")
    assert _get(client, "failures", project_id=project).json()["total"] == 1
    writer = client.delete(
        f"/api/v1/record-history/failures/{entry}", headers=key([(project, "write")])
    )
    assert writer.status_code == 204
