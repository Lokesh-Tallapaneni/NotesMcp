"""A project can be filed under another, but never under itself or one of its own sub-projects."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _project(client: TestClient, name: str, parent: str | None = None) -> str:  # noqa: F811
    body = {"name": name, "parent_id": parent}
    return str(
        client.post("/api/v1/projects/manage", json={"action": "create", **body}, headers=H).json()[
            "id"
        ]
    )


def _move(client: TestClient, project: str, parent: str | None):  # noqa: F811
    body = {"project_id": project, "parent_id": parent}
    return client.post("/api/v1/projects/manage", json={"action": "move", **body}, headers=H)


def _parent_of(client: TestClient, project: str) -> str | None:  # noqa: F811
    listing = client.post("/api/v1/projects/list", json={"include_archived": True}, headers=H)
    row = next(p for p in listing.json()["projects"] if p["id"] == project)
    return row.get("parent_id")


def test_a_project_cannot_be_its_own_parent(client: TestClient) -> None:  # noqa: F811
    a = _project(client, "A")
    assert _move(client, a, a).status_code == 422
    assert _parent_of(client, a) is None


def test_a_project_cannot_move_under_its_child(client: TestClient) -> None:  # noqa: F811
    a = _project(client, "A")
    b = _project(client, "B", a)
    assert _move(client, a, b).status_code == 422
    assert _parent_of(client, a) is None


def test_a_project_cannot_move_under_a_distant_descendant(client: TestClient) -> None:  # noqa: F811
    a = _project(client, "A")
    b = _project(client, "B", a)
    c = _project(client, "C", b)
    assert _move(client, a, c).status_code == 422


def test_moving_under_a_sibling_or_to_the_top_still_works(client: TestClient) -> None:  # noqa: F811
    a = _project(client, "A")
    b = _project(client, "B")
    assert _move(client, a, b).status_code == 200
    assert _parent_of(client, a) == b
    assert _move(client, a, None).status_code == 200
    assert _parent_of(client, a) is None


def test_a_parent_that_does_not_exist_is_not_found(client: TestClient) -> None:  # noqa: F811
    a = _project(client, "A")
    assert _move(client, a, "01NOSUCHPROJECT000000000000").status_code == 404


def test_a_project_name_is_capped_like_an_item_title(client: TestClient) -> None:  # noqa: F811
    long = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "p" * 201}, headers=H
    )
    assert long.status_code == 422
    assert long.json()["details"] == {"field": "name", "reason": "must be <= 200 chars"}
    a = _project(client, "p" * 200)
    renamed = client.post(
        "/api/v1/projects/manage",
        json={"action": "rename", "project_id": a, "name": "q" * 201},
        headers=H,
    )
    assert renamed.status_code == 422


def test_an_empty_project_name_is_refused(client: TestClient) -> None:  # noqa: F811
    response = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "   "}, headers=H
    )
    assert response.status_code == 422
    assert response.json()["details"]["reason"] == "must not be empty"
