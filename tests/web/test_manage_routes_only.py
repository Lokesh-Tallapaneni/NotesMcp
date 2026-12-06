"""Projects, dependencies and bulk changes go through one consolidated route each.

``/projects/manage``, ``/dependencies/manage`` and ``/bulk/apply`` take an ``action``; the
single-purpose routes that did the same work are gone. Restoring an archived project is not part of
``manage_project`` (agents cannot undo an archive), so ``/projects/unarchive`` stays.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}

REMOVED = [
    "/api/v1/projects/create",
    "/api/v1/projects/rename",
    "/api/v1/projects/move",
    "/api/v1/projects/archive",
    "/api/v1/dependencies/add",
    "/api/v1/dependencies/remove",
    "/api/v1/bulk/archive",
    "/api/v1/bulk/snooze",
    "/api/v1/bulk/tag",
]


@pytest.fixture
def client() -> Iterator[TestClient]:
    import asyncio

    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize("path", REMOVED)
def test_the_single_purpose_routes_are_gone(client: TestClient, path: str) -> None:
    r = client.post(path, json={}, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def _manage(client: TestClient, **body: object) -> dict:
    r = client.post("/api/v1/projects/manage", json=body, headers=H)
    assert r.status_code == (201 if body.get("action") == "create" else 200), r.text
    return r.json()


def test_one_route_creates_renames_moves_and_archives_a_project(client: TestClient) -> None:
    parent = _manage(client, action="create", name="Parent")
    child = _manage(client, action="create", name="Child", parent_id=parent["id"])
    assert child["parent_id"] == parent["id"]
    renamed = _manage(client, action="rename", project_id=child["id"], name="Renamed")
    assert renamed["name"] == "Renamed"
    root = _manage(client, action="move", project_id=child["id"], parent_id="")
    assert root["parent_id"] is None
    assert _manage(client, action="archive", project_id=child["id"]) == {"ok": True}


def test_an_archived_project_is_restored_by_its_own_route(client: TestClient) -> None:
    made = _manage(client, action="create", name="Back again")
    _manage(client, action="archive", project_id=made["id"])
    r = client.post("/api/v1/projects/unarchive", json={"project_id": made["id"]}, headers=H)
    assert r.status_code == 200 and r.json()["archived"] is False


def test_one_route_adds_and_removes_a_dependency(client: TestClient) -> None:
    a = client.post("/api/v1/items", json={"title": "a", "is_task": True}, headers=H).json()["id"]
    b = client.post("/api/v1/items", json={"title": "b", "is_task": True}, headers=H).json()["id"]
    for action in ("add", "remove"):
        r = client.post(
            "/api/v1/dependencies/manage",
            json={"action": action, "blocker_id": a, "blocked_id": b},
            headers=H,
        )
        assert r.status_code == 200 and r.json() == {"ok": True}, (action, r.text)


def test_bulk_apply_covers_archive_snooze_and_tag(client: TestClient) -> None:
    client.post("/api/v1/items", json={"title": "bulk me", "is_task": True}, headers=H)
    query = {"is_task": True}
    for body in (
        {"action": "tag", "query": query, "add": ["triage"]},
        {"action": "snooze", "query": query, "until": "2099-01-01"},
        {"action": "archive", "query": {"is_task": True, "include_snoozed": True}},
    ):
        r = client.post("/api/v1/bulk/apply", json=body, headers=H)
        assert r.status_code == 200, (body["action"], r.text)
        assert r.json()["applied"] >= 1
