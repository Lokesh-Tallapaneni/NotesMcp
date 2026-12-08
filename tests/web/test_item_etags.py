"""Item reads and edits carry an ETag; If-Match on an edit is honoured, never ignored (API-014)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


def _new_item(client: TestClient) -> str:
    created = client.post("/api/v1/items", json={"title": "Pay rent", "is_task": True}, headers=H)
    return str(created.json()["id"])


def test_a_read_and_an_edit_answer_with_the_updated_at_as_etag(client: TestClient) -> None:
    item_id = _new_item(client)
    read = client.get(f"/api/v1/items/{item_id}")
    assert read.headers["etag"] == f'"{read.json()["item"]["updated_at"]}"'
    edited = client.patch(f"/api/v1/items/{item_id}", json={"title": "Pay rent!"}, headers=H)
    assert edited.headers["etag"] == f'"{edited.json()["updated_at"]}"'


def test_a_matching_if_match_applies_the_edit(client: TestClient) -> None:
    item_id = _new_item(client)
    tag = client.get(f"/api/v1/items/{item_id}").headers["etag"]
    r = client.patch(
        f"/api/v1/items/{item_id}", json={"title": "New"}, headers={**H, "If-Match": tag}
    )
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "New"


def test_a_stale_if_match_is_refused_with_412_and_changes_nothing(client: TestClient) -> None:
    item_id = _new_item(client)
    old = client.get(f"/api/v1/items/{item_id}").headers["etag"]
    client.patch(f"/api/v1/items/{item_id}", json={"title": "Moved on"}, headers=H)
    r = client.patch(
        f"/api/v1/items/{item_id}", json={"title": "Lost update"}, headers={**H, "If-Match": old}
    )
    assert r.status_code == 412, r.text
    assert r.json()["code"] == "precondition_failed"
    current = client.get(f"/api/v1/items/{item_id}").json()["item"]
    assert current["title"] == "Moved on"
    assert r.json()["details"]["current_updated_at"] == current["updated_at"]


@pytest.mark.parametrize("header", ['"bogus"', "bogus", '"a", "b"'])
def test_a_malformed_or_unknown_if_match_is_never_ignored(client: TestClient, header: str) -> None:
    item_id = _new_item(client)
    r = client.patch(
        f"/api/v1/items/{item_id}", json={"title": "x"}, headers={**H, "If-Match": header}
    )
    assert r.status_code in {400, 412, 422}, r.text
    assert client.get(f"/api/v1/items/{item_id}").json()["item"]["title"] == "Pay rent"


def test_if_match_and_a_different_expected_updated_at_are_refused(client: TestClient) -> None:
    item_id = _new_item(client)
    tag = client.get(f"/api/v1/items/{item_id}").headers["etag"]
    r = client.patch(
        f"/api/v1/items/{item_id}",
        json={"title": "x", "expected_updated_at": "2020-01-01T00:00:00+00:00"},
        headers={**H, "If-Match": tag},
    )
    assert r.status_code in {400, 422}, r.text
    assert r.json()["details"]["field"] == "expected_updated_at"


def test_without_if_match_a_stale_expected_updated_at_is_still_409(client: TestClient) -> None:
    item_id = _new_item(client)
    r = client.patch(
        f"/api/v1/items/{item_id}",
        json={"title": "x", "expected_updated_at": "2020-01-01T00:00:00+00:00"},
        headers=H,
    )
    assert r.status_code == 409
    assert r.json()["code"] == "stale_write"


@pytest.mark.parametrize(
    "change",
    [
        {"priority": "high"},
        {"repeat": "weekly"},
        {"plan": "2030-01-02"},
        {"pinned": True},
    ],
)
def test_a_change_kept_beside_the_item_moves_its_version(
    client: TestClient, change: dict[str, object]
) -> None:
    item_id = _new_item(client)
    old = client.get(f"/api/v1/items/{item_id}").headers["etag"]
    changed = client.patch(f"/api/v1/items/{item_id}", json=change, headers=H)
    assert changed.status_code == 200, changed.text
    assert changed.headers["etag"] != old
    assert client.get(f"/api/v1/items/{item_id}").headers["etag"] == changed.headers["etag"]
    # A client still holding the old version is told, instead of overwriting the change.
    stale = client.patch(
        f"/api/v1/items/{item_id}", json={"title": "Lost update"}, headers={**H, "If-Match": old}
    )
    assert stale.status_code == 412, stale.text


def test_setting_what_is_already_set_keeps_the_version(client: TestClient) -> None:
    item_id = _new_item(client)
    first = client.patch(
        f"/api/v1/items/{item_id}", json={"priority": "high", "pinned": True}, headers=H
    )
    again = client.patch(
        f"/api/v1/items/{item_id}", json={"priority": "high", "pinned": True}, headers=H
    )
    assert again.headers["etag"] == first.headers["etag"]


@pytest.mark.parametrize(
    "change",
    [
        {"add_tags": ["home"]},
        {"remove_tags": ["work"]},
        {"assignee": "Bob"},
        {"snoozed_until": "2031-01-01T09:00:00+00:00"},
    ],
)
def test_repeating_an_edit_keeps_the_version(client: TestClient, change: dict[str, object]) -> None:
    # A no-op must not move the ETag, or another client's If-Match fails for nothing.
    item_id = _new_item(client)
    first = client.patch(f"/api/v1/items/{item_id}", json=change, headers=H)
    assert first.status_code == 200, first.text
    again = client.patch(f"/api/v1/items/{item_id}", json=change, headers=H)
    assert again.status_code == 200, again.text
    assert again.headers["etag"] == first.headers["etag"]


def test_a_current_if_match_covers_a_priority_and_an_assignee_in_one_edit(
    client: TestClient,
) -> None:
    item_id = _new_item(client)
    tag = client.get(f"/api/v1/items/{item_id}").headers["etag"]
    r = client.patch(
        f"/api/v1/items/{item_id}",
        json={"priority": "high", "assignee": "Bob"},
        headers={**H, "If-Match": tag},
    )
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == "high" and r.json()["assignee"] == "Bob"
