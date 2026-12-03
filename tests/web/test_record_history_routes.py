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
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Hist"}, headers=H
    ).json()["id"]
    body = {"project_id": project, "definition": _loose(mode)}
    made = client.post("/api/v1/record-types/manage", json={"action": "define", **body}, headers=H)
    assert made.status_code == 200, made.text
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
    client.post(
        "/api/v1/record-types/manage",
        json={"action": "edit", "type_id": type_id, "definition": edited},
        headers=H,
    )
    versions = _get(client, "versions", project_id=project, type_name="Loose").json()["versions"]
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["summary"] == "Added field note"


def test_violations_list_what_a_report_mode_write_broke(client: TestClient) -> None:  # noqa: F811
    project, _ = _setup(client)
    bad = _write(client, project, {"n": -1}).json()["record"]["id"]
    listed = _get(client, "violations", project_id=project, type_name="Loose").json()
    assert listed["total"] == 1 and listed["rows"][0]["id"] == bad
    assert listed["rows"][0]["errors"][0]["rule"] == "minimum"
    by_rule = _get(client, "violations", project_id=project, type_name="Loose", rule="required")
    assert by_rule.json()["total"] == 0
    described = client.get(f"/api/v1/record-types?project_id={project}", headers=H).json()
    assert described["types"][0]["violations"] == 1


def test_a_rejected_write_is_logged_and_can_be_dismissed(client: TestClient) -> None:  # noqa: F811
    project, _ = _setup(client, "enforce")
    assert _write(client, project, {"n": -1}).status_code == 422
    log = _get(client, "failures", project_id=project).json()
    assert log["total"] == 1
    entry = log["entries"][0]
    assert entry["payload"]["values"] == {"n": -1} and entry["errors"][0]["rule"] == "minimum"
    dismiss = client.post(
        f"/api/v1/record-history/failures/{entry['id']}/dismiss", json={}, headers=H
    )
    assert dismiss.status_code == 200
    assert _get(client, "failures", project_id=project).json()["total"] == 0
    again = client.post(
        f"/api/v1/record-history/failures/{entry['id']}/dismiss", json={}, headers=H
    )
    assert again.status_code == 404


def test_the_mode_switch_is_refused_while_records_break_the_type(client: TestClient) -> None:  # noqa: F811
    project, type_id = _setup(client)
    bad = _write(client, project, {"n": -1}).json()["record"]["id"]
    refused = client.post(
        "/api/v1/record-types/manage",
        json={"action": "mode", "type_id": type_id, "mode": "enforce"},
        headers=H,
    )
    assert refused.status_code == 409 and "1 record" in refused.json()["message"]
    _write(client, project, {"n": 4}, record_id=bad)
    done = client.post(
        "/api/v1/record-types/manage",
        json={"action": "mode", "type_id": type_id, "mode": "enforce"},
        headers=H,
    )
    assert done.status_code == 200 and done.json()["mode"] == "enforce"
    wrong = client.post(
        "/api/v1/record-types/manage",
        json={"action": "mode", "type_id": type_id, "mode": "loud"},
        headers=H,
    )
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
    entry = failures.json()["entries"][0]["id"]
    dismiss = client.post(
        f"/api/v1/record-history/failures/{entry}/dismiss", json={}, headers=reader
    )
    assert dismiss.status_code == 403
    mode = client.post(
        "/api/v1/record-types/manage",
        json={"action": "mode", "type_id": type_id, "mode": "report"},
        headers=reader,
    )
    assert mode.status_code == 403
