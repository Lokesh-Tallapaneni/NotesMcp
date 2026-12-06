"""Input limits on writes: tag names, tags per call, titles, project names and bodies (422)."""

from __future__ import annotations

import pytest
from veloce import TestClient

H = {"X-Requested-With": "NotesMCP"}


def _item(client: TestClient) -> str:
    return client.post("/api/v1/items", json={"title": "limits"}, headers=H).json()["id"]


def _field_error(response: object, field: str) -> None:
    assert response.status_code == 422, response.text  # type: ignore[attr-defined]
    body = response.json()  # type: ignore[attr-defined]
    assert body["code"] == "validation" and body["details"]["field"] == field, body


def test_a_tag_name_of_100_chars_is_kept_and_101_is_refused(client: TestClient) -> None:
    ok = client.post("/api/v1/items", json={"title": "t", "tags": ["a" * 100]}, headers=H)
    assert ok.status_code == 201
    _field_error(
        client.post("/api/v1/tags/manage", json={"action": "create", "name": "b" * 101}, headers=H),
        "tags",
    )
    _field_error(
        client.post("/api/v1/items", json={"title": "t", "tags": ["c" * 101]}, headers=H), "tags"
    )


@pytest.mark.parametrize("count", [50, 51])
def test_at_most_50_tags_per_call(client: TestClient, count: int) -> None:
    names = [f"t{n}" for n in range(count)]
    item = _item(client)
    created = client.post("/api/v1/items", json={"title": "t", "tags": names}, headers=H)
    patched = client.patch(f"/api/v1/items/{item}", json={"add_tags": names}, headers=H)
    if count == 50:
        assert (created.status_code, patched.status_code) == (201, 200)
    else:
        for response in (created, patched):
            _field_error(response, "tags")


def test_titles_and_project_names_share_the_200_char_cap(client: TestClient) -> None:
    _field_error(client.post("/api/v1/items", json={"title": "x" * 201}, headers=H), "title")
    _field_error(
        client.post(
            "/api/v1/projects/manage", json={"action": "create", "name": "p" * 201}, headers=H
        ),
        "name",
    )
    assert (
        client.post(
            "/api/v1/projects/manage", json={"action": "create", "name": "p" * 200}, headers=H
        ).status_code
        == 201
    )


def test_a_new_item_body_over_256_kib_is_refused(client: TestClient) -> None:
    big = "x" * (256 * 1024 + 1)
    _field_error(
        client.post("/api/v1/items", json={"title": "big", "body": big}, headers=H), "body"
    )
