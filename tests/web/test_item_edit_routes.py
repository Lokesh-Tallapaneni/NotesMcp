"""One route edits an item's fields; the single-purpose edit routes are gone.

Completion, snooze, due, project, body and tags are all fields of ``PATCH /items/{id}``. Routes
that are not field edits (assignee, labels, status, comments, duplicate, the body checkbox,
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
]

# Item writes that take no conflict check, and why.
NO_CONFLICT_CHECK = {
    "/api/v1/items/{item_id}/comments": "appends; nothing is overwritten",
    "/api/v1/items/{item_id}/attachments": "appends; nothing is overwritten",
    "/api/v1/items/{item_id}/duplicate": "reads the source and creates a new item",
    "/api/v1/items/{item_id}/pin": "a personal overlay, not the item row",
    "/api/v1/items/{item_id}/unpin": "a personal overlay, not the item row",
    "/api/v1/items/{item_id}/plan": "a personal overlay, not the item row",
    "/api/v1/items/{item_id}/priority": "a personal overlay, not the item row",
    "/api/v1/items/{item_id}/repeat": "a personal overlay, not the item row",
    "/api/v1/items/{item_id}/assignee": "known gap: pushes to the source without a check",
    "/api/v1/items/{item_id}/label": "known gap: pushes to the source without a check",
    "/api/v1/items/{item_id}/status": "known gap: pushes to the source without a check",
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
    assert len(writes) >= 8, "the OpenAPI walk found too few item writes"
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
