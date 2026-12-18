"""One route edits an item's fields; the single-purpose edit routes are gone.

Completion, snooze, due, project, body and tags are all fields of ``PATCH /items/{id}``. Routes
that are not field edits (comments, duplicate, the body checkbox,
archive and restore) stay, and every item write either takes ``expected_updated_at`` or is listed
here with the reason it does not.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
ITEM = "/api/v1/items/some-item"

REMOVED = [
    ("post", f"{ITEM}/done"),
    ("post", f"{ITEM}/undone"),
    ("post", f"{ITEM}/complete"),
    ("post", f"{ITEM}/snooze"),
    ("post", f"{ITEM}/unsnooze"),
    ("patch", f"{ITEM}/body"),
    ("post", ITEM),
    ("post", "/api/v1/items/set-due"),
    ("post", "/api/v1/items/set-project"),
    ("post", "/api/v1/tags/add"),
    ("post", "/api/v1/tags/remove"),
    ("post", f"{ITEM}/labels"),
    ("post", f"{ITEM}/labels/remove"),
    ("post", f"{ITEM}/archive"),
    ("post", f"{ITEM}/restore"),
    ("post", f"{ITEM}/pin"),
    ("post", f"{ITEM}/unpin"),
    ("post", f"{ITEM}/priority"),
    ("post", f"{ITEM}/plan"),
    ("post", f"{ITEM}/repeat"),
]

# Item writes that take no conflict check, and why.
NO_CONFLICT_CHECK = {
    "/api/v1/items/{item_id}/attachments": "appends; nothing is overwritten",
    "/api/v1/items/{item_id}/duplicate": "reads the source and creates a new item",
    "/api/v1/items/{item_id}/comments/{comment_id}": "changes one kept comment, not the item",
    "/api/v1/items/{item_id}/comments/{comment_id}/restore": "brings back one kept comment",
}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize(("method", "url"), REMOVED, ids=[f"{m} {u}" for m, u in REMOVED])
def test_the_single_purpose_edit_routes_are_gone(client: TestClient, method: str, url: str) -> None:
    created = client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H)
    item_id = created.json()["id"]  # a real item: a route that still exists would answer 200
    r = getattr(client, method)(url.replace("some-item", item_id), json={}, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def _properties(spec: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    ref = node.get("$ref")
    if ref:
        target: Any = spec
        for part in ref.lstrip("#/").split("/"):
            target = target[part]
        return dict(target.get("properties", {}))
    return dict(node.get("properties", {}))


def _item_writes(spec: dict[str, Any]) -> dict[str, bool]:
    """Every write under /items/{item_id}: whether its body takes expected_updated_at."""
    found: dict[str, bool] = {}
    for path, ops in spec["paths"].items():
        if not path.startswith("/api/v1/items/{item_id}"):
            continue
        for method, op in ops.items():
            if method not in {"post", "put", "patch", "delete"}:
                continue
            content = (op.get("requestBody") or {}).get("content", {})
            schema = content.get("application/json", {}).get("schema") or {}
            found[f"{method.upper()} {path}"] = "expected_updated_at" in _properties(spec, schema)
    return found


def test_every_item_write_takes_the_conflict_check_or_is_listed(client: TestClient) -> None:
    writes = _item_writes(client.get("/openapi.json").json())
    assert len(writes) >= 5, "the OpenAPI walk found too few item writes"
    unchecked = sorted(
        key
        for key, has in writes.items()
        if not has and key.split(" ", 1)[1] not in NO_CONFLICT_CHECK
    )
    assert unchecked == []


def test_the_conflict_check_list_has_no_stale_entries(client: TestClient) -> None:
    writes = _item_writes(client.get("/openapi.json").json())
    paths = {key.split(" ", 1)[1] for key in writes}
    assert sorted(set(NO_CONFLICT_CHECK) - paths) == []
    assert (
        sorted(p for p in NO_CONFLICT_CHECK if any(h for k, h in writes.items() if k.endswith(p)))
        == []
    )


@pytest.mark.parametrize("word", ["yes", "off", "1", "no"])
def test_a_word_for_done_is_refused_and_the_task_is_untouched(
    client: TestClient, word: str
) -> None:
    made = client.post("/api/v1/items", json={"title": "Pay rent", "is_task": True}, headers=H)
    item_id = made.json()["id"]
    r = client.patch(f"/api/v1/items/{item_id}", json={"done": word}, headers=H)
    assert r.status_code == 422, r.text
    assert client.get(f"/api/v1/items/{item_id}", headers=H).json()["item"]["done"] is False


def test_null_for_a_flag_with_a_default_reads_as_the_default(client: TestClient) -> None:
    made = client.post("/api/v1/items", json={"title": "Note", "is_task": None}, headers=H)
    assert made.status_code in (200, 201) and made.json()["is_task"] is False


@pytest.mark.parametrize("done", [True, False])
def test_a_note_can_be_neither_completed_nor_reopened(client: TestClient, done: bool) -> None:
    # One rule with bulk, which skips a note as not_a_task for both actions.
    note = client.post("/api/v1/items", json={"title": "Plain note"}, headers=H).json()["id"]
    r = client.patch(f"/api/v1/items/{note}", json={"done": done}, headers=H)
    assert r.status_code == 422, r.text
    assert "note" in r.json()["message"]
    bulk = client.post(
        "/api/v1/bulk/apply",
        json={"action": "complete" if done else "reopen", "ids": [note]},
        headers=H,
    ).json()
    assert bulk["applied"] == 0


def test_a_note_turned_into_a_task_can_be_completed_in_the_same_edit(client: TestClient) -> None:
    # done was applied before is_task, so this was refused as "turn it into a task first".
    note = client.post("/api/v1/items", json={"title": "Plain note"}, headers=H).json()["id"]
    r = client.patch(f"/api/v1/items/{note}", json={"is_task": True, "done": True}, headers=H)
    assert r.status_code == 200, r.text
    item = client.get(f"/api/v1/items/{note}", headers=H).json()["item"]
    assert item["is_task"] is True and item["done"] is True


def test_a_task_cannot_become_a_done_note(client: TestClient) -> None:
    # It became a note marked done, a state no other write can make.
    task = client.post("/api/v1/items", json={"title": "Task", "is_task": True}, headers=H)
    tid = task.json()["id"]
    r = client.patch(f"/api/v1/items/{tid}", json={"is_task": False, "done": True}, headers=H)
    assert r.status_code == 422 and "note" in r.json()["message"], r.text
    item = client.get(f"/api/v1/items/{tid}", headers=H).json()["item"]
    assert item["is_task"] is True and item["done"] is False


@pytest.mark.parametrize(
    ("args", "status", "words"),
    [
        ({"action": "tag", "add_tags": [""]}, 422, "tag name must not be empty"),
        ({"action": "tag", "remove_tags": ["   "]}, 422, "tag name must not be empty"),
        ({"action": "move", "project_id": "01NOPROJECT0000000000000000"}, 404, "project not found"),
        # A blank value clears nothing on the single edit; null is the one way to clear.
        ({"action": "move", "project_id": ""}, 422, "send null to clear it"),
        ({"action": "set_due", "due": " "}, 422, "send null to clear it"),
    ],
)
def test_a_bulk_argument_wrong_for_every_item_is_refused_once(
    client: TestClient, args: dict[str, Any], status: int, words: str
) -> None:
    # As the single edit answers; per item it read "applied 0, skipped 1" with the same error.
    task = client.post("/api/v1/items", json={"title": "Bulk me", "is_task": True}, headers=H)
    r = client.post("/api/v1/bulk/apply", json={**args, "ids": [task.json()["id"]]}, headers=H)
    assert r.status_code == status, r.text
    assert words in r.json()["message"]
