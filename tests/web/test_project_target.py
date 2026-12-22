"""A project's target date is its ``target`` field, set and cleared with a PATCH of the project."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient) -> str:  # noqa: F811
    return str(client.post("/api/v1/projects", json={"name": "Launch"}, headers=H).json()["id"])


def _target(client: TestClient, project_id: str, target: object):  # noqa: F811
    return client.patch(f"/api/v1/projects/{project_id}", json={"target": target}, headers=H)


def test_the_old_target_route_is_gone(client: TestClient) -> None:  # noqa: F811
    project_id = _project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/target", json={"target": "2030-01-01"}, headers=H
    )
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_target_sets_and_clears_the_date(client: TestClient) -> None:  # noqa: F811
    project_id = _project(client)
    day = (datetime.now(UTC) + timedelta(days=17)).date().isoformat()
    r = _target(client, project_id, day)
    assert r.status_code == 200 and r.json()["target_at"].startswith(day)
    view = client.get(f"/api/ui/projects/{project_id}/view", headers=H).json()
    assert view["days_to_target"] == 17
    cleared = _target(client, project_id, None).json()
    assert cleared["target_at"] is None and cleared["id"] == project_id
    assert client.get(f"/api/ui/projects/{project_id}/view", headers=H).json()["target_at"] is None


def test_an_unreadable_target_and_an_unknown_project_are_refused(client: TestClient) -> None:  # noqa: F811
    project_id = _project(client)
    bad = _target(client, project_id, "whenever it is done")
    assert bad.status_code == 422 and bad.json()["details"]["field"] == "target"
    assert _target(client, "01NOSUCHPROJECT0000000000", "2030-01-01").status_code == 404


def test_a_project_read_carries_its_target(client: TestClient) -> None:  # noqa: F811
    project_id = _project(client)
    _target(client, project_id, "2030-01-01")
    one = client.get(f"/api/v1/projects/{project_id}", headers=H).json()
    listed = client.get("/api/v1/projects", headers=H).json()["items"]
    assert one["target_at"].startswith("2030-01-01")
    assert [p["target_at"] for p in listed if p["id"] == project_id] == [one["target_at"]]


def test_target_is_a_write_and_other_actions_refuse_a_target(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/projects",
        json={"name": "X", "target": "2030-01-01"},
        headers=H,
    )
    assert r.status_code == 422 and r.json()["details"]["field"] == "target"


def test_a_key_that_may_only_read_the_project_cannot_set_its_target(
    client: TestClient,  # noqa: F811
) -> None:
    project_id = _project(client)
    token = asyncio.run(
        ak.mint(
            client.app.state.service.cache,
            label="reader",
            scope="write",
            projects=[(project_id, "read")],
        )
    ).token
    reader = {**H, "Authorization": f"Bearer {token}"}
    for body in ({"target": "2030-01-01"}, {"name": "Renamed", "target": "2030-01-01"}):
        r = client.patch(f"/api/v1/projects/{project_id}", json=body, headers=reader)
        assert (r.status_code, r.json()["code"]) == (403, "insufficient_scope"), r.json()
    project = client.get(f"/api/v1/projects/{project_id}", headers=H).json()
    assert (project["name"], project["target_at"]) == ("Launch", None)
