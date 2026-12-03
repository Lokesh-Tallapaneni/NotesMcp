"""Idempotent creates over HTTP: items, projects, manage_project, and their error responses."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _post(client: TestClient, path: str, body: dict[str, object]):  # noqa: F811
    return client.post(path, json=body, headers=H)


def _project_count(client: TestClient) -> int:  # noqa: F811
    return int(_post(client, "/api/v1/projects/list", {}).json()["total"])


def test_item_retry_returns_the_first_item(client: TestClient) -> None:  # noqa: F811
    body = {"title": "milk", "tags": ["b", "a"], "idempotency_key": "phone-1"}
    first = _post(client, "/api/v1/items", body)
    again = _post(client, "/api/v1/items", {**body, "tags": ["a", "b"]})
    assert first.status_code == again.status_code == 200
    assert first.json()["id"] == again.json()["id"]


def test_item_key_reused_with_other_content_is_409(client: TestClient) -> None:  # noqa: F811
    _post(client, "/api/v1/items", {"title": "milk", "idempotency_key": "phone-1"})
    r = _post(client, "/api/v1/items", {"title": "bread", "idempotency_key": "phone-1"})
    assert r.status_code == 409, r.text
    assert "already used for a different item request" in r.text


def test_project_create_retry_returns_the_first_project(client: TestClient) -> None:  # noqa: F811
    body = {"action": "create", "name": "Q3", "idempotency_key": "phone-p1"}
    first = _post(client, "/api/v1/projects/manage", body)
    again = _post(client, "/api/v1/projects/manage", body)
    assert first.status_code == again.status_code == 200
    assert first.json()["id"] == again.json()["id"]
    assert _project_count(client) == 1


def test_project_create_without_a_key_still_creates_each_time(client: TestClient) -> None:  # noqa: F811
    _post(client, "/api/v1/projects/manage", {"action": "create", "name": "Q3"})
    _post(client, "/api/v1/projects/manage", {"action": "create", "name": "Q4"})
    assert _project_count(client) == 2


def test_a_repeat_without_a_key_is_refused_as_a_same_name_sibling(client: TestClient) -> None:  # noqa: F811
    _post(client, "/api/v1/projects/manage", {"action": "create", "name": "Q3"})
    r = client.post(
        "/api/v1/projects/manage",
        json={"action": "create", "name": "Q3"},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 409 and _project_count(client) == 1


def test_project_key_reused_for_another_name_is_409(client: TestClient) -> None:  # noqa: F811
    _post(
        client,
        "/api/v1/projects/manage",
        {"action": "create", "name": "Q3", "idempotency_key": "p"},
    )
    r = _post(
        client,
        "/api/v1/projects/manage",
        {"action": "create", "name": "Q4", "idempotency_key": "p"},
    )
    assert r.status_code == 409, r.text
    assert "already used for a different project request" in r.text
    assert _project_count(client) == 1


def test_manage_project_create_honours_the_key(client: TestClient) -> None:  # noqa: F811
    body = {"action": "create", "name": "Q3", "idempotency_key": "mcp-1"}
    first = _post(client, "/api/v1/projects/manage", body)
    again = _post(client, "/api/v1/projects/manage", body)
    assert first.json()["id"] == again.json()["id"]
    assert _project_count(client) == 1


def test_manage_project_refuses_a_key_on_other_actions(client: TestClient) -> None:  # noqa: F811
    pid = _post(client, "/api/v1/projects/manage", {"action": "create", "name": "Q3"}).json()["id"]
    r = _post(
        client,
        "/api/v1/projects/manage",
        {"action": "rename", "project_id": pid, "name": "Q4", "idempotency_key": "k"},
    )
    assert r.status_code == 422, r.text
    assert "idempotency_key" in r.text


@pytest.mark.parametrize("key", ["", "   ", "x" * 201])
@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/items", {"title": "t"}),
        ("/api/v1/projects/manage", {"action": "create", "name": "p"}),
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
