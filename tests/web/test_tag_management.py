"""Renaming or merging a tag keeps names in one shape and keeps search in step."""

from __future__ import annotations

from urllib.parse import urlencode

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, tags: list[str]) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, "tags": tags}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _manage(client: TestClient, action: str, name: str, new_name: str | None = None):  # noqa: F811
    body = {"action": action, "name": name, "new_name": new_name}
    return client.post("/api/v1/tags/manage", json=body, headers=H)


def _tag_names(client: TestClient) -> list[str]:  # noqa: F811
    return [t["name"] for t in client.post("/api/v1/tags/list", headers=H).json()["tags"]]


def _hits(client: TestClient, text: str) -> set[str]:  # noqa: F811
    query = urlencode({"text": text, "limit": 50})
    found = client.post(f"/api/v1/queries/search?{query}", headers=H).json()["items"]
    return {item["title"] for item in found}


def test_a_new_name_is_stored_in_the_same_shape_as_every_other_tag(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    assert _manage(client, "rename", "alpha", "Work Stuff").status_code == 200
    assert _tag_names(client) == ["work-stuff"]


def test_the_old_name_can_be_given_in_any_case(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    assert _manage(client, "rename", "ALPHA", "beta").status_code == 200
    assert _tag_names(client) == ["beta"]


def test_renaming_onto_a_case_variant_of_an_existing_tag_is_a_conflict(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "one", ["alpha"])
    _make(client, "two", ["beta"])
    assert _manage(client, "rename", "alpha", "BETA").status_code == 409
    assert sorted(_tag_names(client)) == ["alpha", "beta"]


def test_a_blank_new_name_is_refused(client: TestClient) -> None:  # noqa: F811
    _make(client, "one", ["alpha"])
    assert _manage(client, "rename", "alpha", "   ").status_code == 422
    assert _tag_names(client) == ["alpha"]


def test_search_follows_a_rename(client: TestClient) -> None:  # noqa: F811
    _make(client, "tagged", ["ftsold"])
    assert _hits(client, "ftsold") == {"tagged"}
    _manage(client, "rename", "ftsold", "ftsnew")
    assert _hits(client, "ftsold") == set()
    assert _hits(client, "ftsnew") == {"tagged"}


def test_search_follows_a_merge(client: TestClient) -> None:  # noqa: F811
    _make(client, "moved", ["msrc"])
    _make(client, "stayed", ["mdst"])
    _manage(client, "merge", "msrc", "mdst")
    assert _hits(client, "msrc") == set()
    assert _hits(client, "mdst") == {"moved", "stayed"}


def test_adding_the_new_name_later_finds_the_same_tag(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "one", ["alpha"])
    _manage(client, "rename", "alpha", "Work Stuff")
    other = _make(client, "two", [])
    client.patch(f"/api/v1/items/{other}", json={"add_tags": ["Work Stuff"]}, headers=H)
    assert _tag_names(client) == ["work-stuff"]
    assert item != other
