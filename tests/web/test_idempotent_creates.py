"""Idempotent creates over HTTP: items, projects, and their error responses."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _post(client: TestClient, path: str, body: dict[str, object]):  # noqa: F811
    return client.post(path, json=body, headers=H)


def _project_count(client: TestClient) -> int:  # noqa: F811
    return int(client.get("/api/v1/projects", headers=H).json()["total"])


def test_item_retry_returns_the_first_item(client: TestClient) -> None:  # noqa: F811
    body = {"title": "milk", "tags": ["b", "a"], "idempotency_key": "phone-1"}
    first = _post(client, "/api/v1/items", body)
    again = _post(client, "/api/v1/items", {**body, "tags": ["a", "b"]})
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]


def test_item_key_reused_with_other_content_is_409(client: TestClient) -> None:  # noqa: F811
    _post(client, "/api/v1/items", {"title": "milk", "idempotency_key": "phone-1"})
    r = _post(client, "/api/v1/items", {"title": "bread", "idempotency_key": "phone-1"})
    assert r.status_code == 409, r.text
    assert "already used for a different item request" in r.text


def test_project_create_retry_returns_the_first_project(client: TestClient) -> None:  # noqa: F811
    body = {"name": "Q3", "idempotency_key": "phone-p1"}
    first = _post(client, "/api/v1/projects", body)
    again = _post(client, "/api/v1/projects", body)
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    assert _project_count(client) == 1


def test_project_create_without_a_key_still_creates_each_time(client: TestClient) -> None:  # noqa: F811
    _post(client, "/api/v1/projects", {"name": "Q3"})
    _post(client, "/api/v1/projects", {"name": "Q4"})
    assert _project_count(client) == 2


def test_a_repeat_without_a_key_is_refused_as_a_same_name_sibling(client: TestClient) -> None:  # noqa: F811
    _post(client, "/api/v1/projects", {"name": "Q3"})
    r = client.post(
        "/api/v1/projects",
        json={"name": "Q3"},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 409 and _project_count(client) == 1


def test_project_key_reused_for_another_name_is_409(client: TestClient) -> None:  # noqa: F811
    _post(
        client,
        "/api/v1/projects",
        {"name": "Q3", "idempotency_key": "p"},
    )
    r = _post(
        client,
        "/api/v1/projects",
        {"name": "Q4", "idempotency_key": "p"},
    )
    assert r.status_code == 409, r.text
    assert "already used for a different project request" in r.text
    assert _project_count(client) == 1


def test_a_project_update_takes_no_idempotency_key(client: TestClient) -> None:  # noqa: F811
    pid = _post(client, "/api/v1/projects", {"name": "Q3"}).json()["id"]
    r = client.patch(
        f"/api/v1/projects/{pid}",
        json={"name": "Q4", "idempotency_key": "k"},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 422, r.text
    assert "idempotency_key" in r.text


@pytest.mark.parametrize("key", ["", "   ", "x" * 201])
@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/items", {"title": "t"}),
        ("/api/v1/projects", {"name": "p"}),
    ],
)
def test_invalid_keys_are_validation_errors(
    client: TestClient,  # noqa: F811
    path: str,
    body: dict[str, object],
    key: str,
) -> None:
    r = _post(client, path, {**body, "idempotency_key": key})
    assert r.status_code == 422, r.text
    assert "idempotency_key" in r.text
    assert _project_count(client) == 0


def _history_ops(client: TestClient, item_id: str) -> list[str]:  # noqa: F811
    rows = client.get(f"/api/v1/changes?item_id={item_id}", headers=H).json()["items"]
    return [str(r["op"]) for r in rows]


def test_an_item_retry_logs_the_creation_once(client: TestClient) -> None:  # noqa: F811
    body = {"title": "milk", "is_task": True, "idempotency_key": "phone-2"}
    item_id = _post(client, "/api/v1/items", body).json()["id"]
    _post(client, "/api/v1/items", body)
    _post(client, "/api/v1/items", body)
    assert _history_ops(client, item_id) == ["add_item"]


def test_a_write_after_a_retry_is_still_logged(client: TestClient) -> None:  # noqa: F811
    body = {"title": "milk", "idempotency_key": "phone-3"}
    item_id = _post(client, "/api/v1/items", body).json()["id"]
    _post(client, "/api/v1/items", body)
    other = _post(client, "/api/v1/items", {"title": "bread"}).json()["id"]
    client.patch(f"/api/v1/items/{item_id}", json={"title": "oat milk"}, headers=H)
    assert _history_ops(client, other) == ["add_item"]
    assert sorted(_history_ops(client, item_id)) == ["add_item", "update_item"]
