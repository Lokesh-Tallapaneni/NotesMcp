"""A project's target date is the ``target`` action of ``POST /projects/manage``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient) -> str:  # noqa: F811
    body = {"action": "create", "name": "Launch"}
    return str(client.post("/api/v1/projects/manage", json=body, headers=H).json()["id"])


def _target(client: TestClient, project_id: str, target: object):  # noqa: F811
    body = {"action": "target", "project_id": project_id, "target": target}
    return client.post("/api/v1/projects/manage", json=body, headers=H)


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
    view = client.get(f"/api/v1/projects/{project_id}/view", headers=H).json()
    assert view["days_to_target"] == 17
    assert _target(client, project_id, None).json() == {"target_at": None}
    assert client.get(f"/api/v1/projects/{project_id}/view", headers=H).json()["target_at"] is None


def test_an_unreadable_target_and_an_unknown_project_are_refused(client: TestClient) -> None:  # noqa: F811
    project_id = _project(client)
    bad = _target(client, project_id, "whenever it is done")
    assert bad.status_code == 422 and bad.json()["details"]["field"] == "target"
    assert _target(client, "01NOSUCHPROJECT0000000000", "2030-01-01").status_code == 404


def test_target_needs_a_project_id(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/projects/manage", json={"action": "target", "target": "x"}, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "project_id"


def test_target_is_a_write_and_other_actions_refuse_a_target(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/projects/manage",
        json={"action": "create", "name": "X", "target": "2030-01-01"},
        headers=H,
    )
    assert r.status_code == 422 and r.json()["details"]["field"] == "target"
