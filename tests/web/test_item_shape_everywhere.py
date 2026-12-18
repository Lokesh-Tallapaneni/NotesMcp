"""An item reads the same through every tool that returns items (audit P1-7).

``today``, ``review`` and ``find_items`` report a pinned item as pinned and carry its tag names,
and a list reads the tags and pins of its own items only, not every tag and pin.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _pinned_tagged_task(client: TestClient) -> str:  # noqa: F811
    due = datetime.now(UTC).isoformat()
    body = {"title": "Pay rent", "is_task": True, "due": due, "tags": ["home", "bills"]}
    item_id = str(client.post("/api/v1/items", json=body, headers=H).json()["id"])
    other = {"title": "Unrelated", "tags": ["elsewhere"]}
    client.post("/api/v1/items", json=other, headers=H)
    r = client.patch(f"/api/v1/items/{item_id}", json={"pinned": True}, headers=H)
    assert r.status_code == 200, r.text
    return item_id


def _shape(item: dict[str, object]) -> tuple[object, object]:
    return item["pinned"], item["tag_names"]


def test_today_review_and_find_items_agree_on_pins_and_tags(client: TestClient) -> None:  # noqa: F811
    item_id = _pinned_tagged_task(client)
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    today = client.get("/api/v1/queries/agent-context", headers=H).json()
    review = client.get("/api/v1/queries/review", params={"since": since}, headers=H).json()
    found = client.get("/api/v1/queries/find-items", params={"ids": item_id}, headers=H).json()
    reads = [
        next(i for bucket in ("overdue", "due_today") for i in today[bucket] if i["id"] == item_id),
        next(i for i in review["created"] if i["id"] == item_id),
        found["items"][0],
    ]
    assert [_shape(r) for r in reads] == [(True, ["bills", "home"])] * 3


def test_a_list_reads_only_its_own_items_tags_and_pins(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item_id = _pinned_tagged_task(client)
    cache = client.app.state.service.cache

    async def everything(*_: object, **__: object) -> object:
        raise AssertionError("a list read every tag or pin")

    monkeypatch.setattr(cache, "get_pinned_times", everything)
    monkeypatch.setattr(cache, "list_tag_rows", everything)
    found = client.get("/api/v1/queries/find-items", params={"ids": item_id}, headers=H)
    assert _shape(found.json()["items"][0]) == (True, ["bills", "home"])
