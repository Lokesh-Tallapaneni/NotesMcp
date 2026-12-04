"""An edit with several fields either applies all of them or none: a bad one changes nothing."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
NO_SUCH_PROJECT = "01NOSUCHPROJECT000000000000"


def _task(client: TestClient, title: str = "original") -> str:  # noqa: F811
    return str(
        client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H).json()["id"]
    )


def _item(client: TestClient, item_id: str) -> dict:  # noqa: F811
    view = client.get(f"/api/v1/items/{item_id}/view", headers=H).json()
    return view.get("item", view)


@pytest.mark.parametrize(
    ("bad", "status"),
    [
        ({"project_id": NO_SUCH_PROJECT}, 404),
        ({"add_tags": ["  "]}, 422),
        ({"remove_tags": [""]}, 422),
        ({"parent_id": "SELF"}, 422),
        ({"parent_id": "01NOSUCHITEM00000000000000"}, 404),
    ],
)
def test_a_bad_field_leaves_the_good_fields_unapplied(
    client: TestClient,  # noqa: F811
    bad: dict[str, object],
    status: int,
) -> None:
    item = _task(client)
    patch = {k: (item if v == "SELF" else v) for k, v in bad.items()}
    response = client.patch(
        f"/api/v1/items/{item}", json={"title": "changed", "body": "new body", **patch}, headers=H
    )
    assert response.status_code == status
    now = _item(client, item)
    assert now["title"] == "original"
    assert now["body"] == ""


def test_the_same_edit_with_valid_fields_applies_every_field(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "P"}, headers=H
    ).json()["id"]
    response = client.patch(
        f"/api/v1/items/{item}",
        json={"title": "changed", "body": "b", "project_id": project, "add_tags": ["x"]},
        headers=H,
    )
    assert response.status_code == 200
    now = _item(client, item)
    assert (now["title"], now["body"], now["project_id"]) == ("changed", "b", project)
