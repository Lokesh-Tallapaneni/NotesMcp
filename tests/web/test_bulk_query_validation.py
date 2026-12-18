"""A bulk action only runs on the items its query names; a query it cannot read is refused."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, tags: list[str] | None = None) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, "tags": tags or []}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _tags_of(client: TestClient, item_id: str) -> list[str]:  # noqa: F811
    item = client.get(f"/api/v1/items/{item_id}", headers=H).json()
    return list(item.get("tag_names") or item.get("tags") or [])


def test_an_unknown_query_field_is_refused_on_bulk_apply_and_nothing_changes(
    client: TestClient,  # noqa: F811
) -> None:
    first = _make(client, "one")
    second = _make(client, "two")
    body = {"action": "tag", "query": {"tag": "nope"}, "add_tags": ["oops"]}
    response = client.post("/api/v1/bulk/apply", json=body, headers=H)
    assert response.status_code == 422
    assert "oops" not in _tags_of(client, first) + _tags_of(client, second)


def test_a_known_query_field_still_selects_only_the_matching_items(
    client: TestClient,  # noqa: F811
) -> None:
    keep = _make(client, "keep", ["triage"])
    other = _make(client, "other")
    body = {"action": "tag", "query": {"is_task": True, "tag_ids": []}, "add_tags": ["all-tasks"]}
    assert client.post("/api/v1/bulk/apply", json=body, headers=H).status_code == 200
    assert "all-tasks" in _tags_of(client, keep)
    assert "all-tasks" in _tags_of(client, other)
