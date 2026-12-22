"""Projects, tags, links, dependencies, records and record types are resources (API-017).

Each is created with ``POST /<plural>``, changed with ``PATCH`` (or a named sub-resource such as
``/archive``) and removed with ``DELETE``; no route takes an ``action`` field any more, and the
per-backend sync and status routes are folded into ``/sources``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}

REMOVED = [
    ("POST", "/api/v1/projects/manage"),
    ("POST", "/api/v1/projects/unarchive"),
    ("POST", "/api/v1/tags/manage"),
    ("POST", "/api/v1/links/manage"),
    ("POST", "/api/v1/dependencies/manage"),
    ("POST", "/api/v1/records/manage"),
    ("POST", "/api/v1/record-types/manage"),
    ("POST", "/api/v1/sources/github/sync"),
    ("GET", "/api/v1/sources/github/sync-status"),
    ("GET", "/health"),
    ("POST", "/api/v1/projects/create"),
    ("POST", "/api/v1/dependencies/add"),
    ("POST", "/api/v1/bulk/archive"),
    # A dependency is a link of type blocks.
    ("POST", "/api/v1/dependencies"),
    ("DELETE", "/api/v1/dependencies"),
]


@pytest.fixture
def client() -> Iterator[TestClient]:
    import asyncio

    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize(("method", "path"), REMOVED)
def test_the_action_routes_are_gone(client: TestClient, method: str, path: str) -> None:
    r = client.request(method, path, json={} if method == "POST" else None, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def _task(client: TestClient, title: str) -> str:
    made = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H)
    return str(made.json()["id"])


def test_a_project_is_created_changed_archived_and_restored(client: TestClient) -> None:
    parent = client.post("/api/v1/projects", json={"name": "Parent"}, headers=H)
    assert parent.status_code == 201
    pid = parent.json()["id"]
    child = client.post("/api/v1/projects", json={"name": "Child", "parent_id": pid}, headers=H)
    cid = child.json()["id"]
    renamed = client.patch(f"/api/v1/projects/{cid}", json={"name": "Renamed"}, headers=H)
    assert renamed.status_code == 200 and renamed.json()["name"] == "Renamed"
    assert renamed.json()["parent_id"] == pid
    root = client.patch(f"/api/v1/projects/{cid}", json={"parent_id": None}, headers=H)
    assert root.json()["parent_id"] is None and root.json()["name"] == "Renamed"
    archived = client.patch(f"/api/v1/projects/{cid}", json={"archived": True}, headers=H)
    assert archived.status_code == 200 and archived.json()["archived"] is True
    restored = client.patch(f"/api/v1/projects/{cid}", json={"archived": False}, headers=H)
    assert restored.status_code == 200 and restored.json()["archived"] is False


@pytest.mark.parametrize(
    ("body", "field"),
    [({"name": None}, "name"), ({"parent_id": ""}, "parent_id"), ({"target": ""}, "target")],
    ids=["null-name", "empty-parent", "empty-target"],
)
def test_a_project_patch_clears_only_with_null(
    client: TestClient, body: dict[str, object], field: str
) -> None:
    pid = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    r = client.patch(f"/api/v1/projects/{pid}", json=body, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == field, r.text


def test_an_empty_project_patch_changes_nothing(client: TestClient) -> None:
    made = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()
    r = client.patch(f"/api/v1/projects/{made['id']}", json={}, headers=H)
    assert r.status_code == 200 and r.json() == {**made, "moved_to_root": False}


def test_a_dependency_is_created_and_deleted(client: TestClient) -> None:
    a, b = _task(client, "a"), _task(client, "b")
    body = {"from_item_id": a, "to_item_id": b, "link_type": "blocks"}
    made = client.post("/api/v1/links", json=body, headers=H)
    assert made.status_code == 201 and made.json() == {**body, "from_record_id": None}
    edge = f"/api/v1/links?from_item_id={a}&to_item_id={b}&link_type=blocks"
    gone = client.delete(edge, headers=H)
    assert gone.status_code == 204 and gone.content == b""
    assert client.delete(edge, headers=H).status_code == 404


def test_a_link_is_created_and_deleted(client: TestClient) -> None:
    a, b = _task(client, "a"), _task(client, "b")
    body = {"from_item_id": a, "to_item_id": b, "link_type": "implements"}
    made = client.post("/api/v1/links", json=body, headers=H)
    assert made.status_code == 201 and made.json() == {**body, "from_record_id": None}
    gone = client.delete(
        f"/api/v1/links?from_item_id={a}&to_item_id={b}&link_type=implements", headers=H
    )
    assert gone.status_code == 204
    assert (
        client.delete(
            f"/api/v1/links?from_item_id={a}&to_item_id={b}&link_type=implements", headers=H
        ).status_code
        == 404
    )


def test_a_link_type_is_given_or_left_out_never_empty(client: TestClient) -> None:
    a, b = _task(client, "a"), _task(client, "b")
    body = {"from_item_id": a, "to_item_id": b, "link_type": ""}
    assert client.post("/api/v1/links", json=body, headers=H).status_code == 422


def _tag_id(client: TestClient, name: str) -> str:
    tags = client.get("/api/v1/tags", headers=H).json()["items"]
    return str(next(t["id"] for t in tags if t["name"] == name))


def test_a_tag_is_created_renamed_merged_and_deleted_by_id(client: TestClient) -> None:
    client.post("/api/v1/items", json={"title": "x", "tags": ["one", "two"]}, headers=H)
    assert client.post("/api/v1/tags", json={"name": "fresh"}, headers=H).status_code == 201
    assert client.post("/api/v1/tags", json={"name": "Fresh"}, headers=H).status_code == 200
    one, two = _tag_id(client, "one"), _tag_id(client, "two")
    renamed = client.patch(f"/api/v1/tags/{one}", json={"name": "uno"}, headers=H)
    assert renamed.status_code == 200 and renamed.json()["name"] == "uno"
    # A name another tag has merges into it.
    merged = client.patch(f"/api/v1/tags/{one}", json={"name": "two"}, headers=H)
    assert merged.status_code == 200 and merged.json()["id"] == two
    assert merged.json()["name"] == "two"
    assert client.delete(f"/api/v1/tags/{two}", headers=H).status_code == 200
    assert client.delete(f"/api/v1/tags/{two}", headers=H).status_code == 404


def test_bulk_apply_covers_archive_snooze_and_tag(client: TestClient) -> None:
    client.post("/api/v1/items", json={"title": "bulk me", "is_task": True}, headers=H)
    query = {"is_task": True}
    for body in (
        {"action": "tag", "query": query, "add_tags": ["triage"]},
        {"action": "snooze", "query": query, "until": "2099-01-01"},
        {"action": "archive", "query": {"is_task": True, "include_snoozed": True}},
    ):
        r = client.post("/api/v1/items/bulk", json=body, headers=H)
        assert r.status_code == 200, (body["action"], r.text)
        assert r.json()["applied"] >= 1
