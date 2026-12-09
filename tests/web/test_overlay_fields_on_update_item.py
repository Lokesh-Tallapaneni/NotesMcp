"""Pin, priority, plan and repeat are fields of ``update_item``; items carry ``pinned``.

The routes ``POST /items/{id}/pin|unpin|priority|plan|repeat`` and the lists ``GET /pins``,
``/priorities``, ``/plans`` and ``/recurrence`` are gone. ``find_items`` takes ``pinned``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
ITEM = "/api/v1/items/some-item"

REMOVED_ON_ITEM = [
    ("post", f"{ITEM}/pin"),
    ("post", f"{ITEM}/unpin"),
    ("post", f"{ITEM}/priority"),
    ("post", f"{ITEM}/plan"),
    ("post", f"{ITEM}/repeat"),
]
REMOVED_LISTS = [
    ("get", "/api/v1/pins"),
    ("get", "/api/v1/priorities"),
    ("get", "/api/v1/plans"),
    ("get", "/api/v1/recurrence"),
]


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


def _task(client: TestClient, title: str = "T") -> str:
    r = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H)
    return str(r.json()["id"])


def _patch(client: TestClient, item: str, **body: object):
    return client.patch(f"/api/v1/items/{item}", json=body, headers=H)


def _view(client: TestClient, item: str) -> dict:
    # The page's planning fields ({rule, label}, {day, evening}) win over the item's flat ones.
    body = client.get(f"/api/ui/items/{item}/view", headers=H).json()
    return {**body["item"], **body}


@pytest.mark.parametrize(("method", "url"), REMOVED_ON_ITEM + REMOVED_LISTS, ids=lambda v: str(v))
def test_the_overlay_routes_are_gone(client: TestClient, method: str, url: str) -> None:
    item = _task(client)
    r = getattr(client, method)(
        url.replace("some-item", item), headers=H, **({"json": {}} if method == "post" else {})
    )
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_pinned_is_a_field_and_rides_on_every_item_read(client: TestClient) -> None:
    pinned, plain = _task(client, "Pinned"), _task(client, "Plain")
    r = _patch(client, pinned, pinned=True)
    assert r.status_code == 200 and r.json()["pinned"] is True
    found = client.get("/api/v1/queries/find-items", headers=H).json()["items"]
    assert {i["id"]: i["pinned"] for i in found} == {pinned: True, plain: False}
    assert client.get(f"/api/v1/items/{pinned}", headers=H).json()["item"]["pinned"] is True
    got = client.get(f"/api/v1/queries/find-items?ids={pinned}&ids={plain}", headers=H)
    assert [i["pinned"] for i in got.json()["items"]] == [True, False]
    hits = client.get("/api/v1/queries/find-items", params={"q": "Pinned"}, headers=H).json()
    assert [i["pinned"] for i in hits["items"]] == [True]
    assert _patch(client, pinned, pinned=False).json()["pinned"] is False


def test_find_items_filters_on_pinned(client: TestClient) -> None:
    a, b = _task(client, "A"), _task(client, "B")
    _patch(client, a, pinned=True)
    only = client.get("/api/v1/queries/find-items", params={"pinned": "true"}, headers=H).json()
    assert [i["id"] for i in only["items"]] == [a]
    rest = client.get("/api/v1/queries/find-items", params={"pinned": "false"}, headers=H).json()
    assert [i["id"] for i in rest["items"]] == [b]


def test_priority_is_set_changed_and_cleared_by_the_field(client: TestClient) -> None:
    item = _task(client)
    assert _patch(client, item, priority="high").status_code == 200
    assert _view(client, item)["priority"] == "high"
    _patch(client, item, priority=None)
    assert _view(client, item)["priority"] is None


def test_plan_and_repeat_are_set_and_cleared_by_their_fields(client: TestClient) -> None:
    item = _task(client)
    assert _patch(client, item, plan="today", plan_evening=True).status_code == 200
    assert _view(client, item)["plan"]["evening"] is True
    assert _patch(client, item, repeat="weekly").status_code == 200
    assert _view(client, item)["repeat"]["rule"]
    _patch(client, item, plan=None, repeat=None)
    view = _view(client, item)
    assert view["plan"] is None and view["repeat"] is None


@pytest.mark.parametrize(
    "bad",
    [{"priority": "critical"}, {"plan": "someday"}, {"repeat": "whenever"}],
    ids=["priority", "plan", "repeat"],
)
def test_a_bad_overlay_value_changes_nothing(client: TestClient, bad: dict[str, str]) -> None:
    item = _task(client, "Before")
    r = _patch(client, item, title="After", pinned=True, **bad)
    assert r.status_code in {400, 422}, r.text[:160]
    view = _view(client, item)
    assert view["title"] == "Before"
    found = client.get("/api/v1/queries/find-items", params={"pinned": "true"}, headers=H).json()
    assert found["items"] == []


def test_a_note_cannot_be_planned_or_repeated_and_nothing_else_changes(client: TestClient) -> None:
    note = str(client.post("/api/v1/items", json={"title": "N"}, headers=H).json()["id"])
    assert _patch(client, note, title="M", plan="today").status_code in {400, 422}
    assert _view(client, note)["title"] == "N"


def test_an_unknown_item_is_a_404(client: TestClient) -> None:
    assert _patch(client, "01JZZZZZZZZZZZZZZZZZZZZZZZ", pinned=True).status_code == 404


def test_a_read_only_key_cannot_set_overlays(client: TestClient) -> None:
    item = _task(client)
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="v", scope="read")).token
    r = client.patch(
        f"/api/v1/items/{item}",
        json={"pinned": True, "priority": "high"},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403
    assert json.loads(client.get("/api/v1/export", headers=H).body)["priorities"] == {}


def test_the_item_view_reports_pinned(client: TestClient) -> None:
    item = _task(client)
    assert _view(client, item)["pinned"] is False
    _patch(client, item, pinned=True)
    assert _view(client, item)["pinned"] is True


def test_a_pinned_item_says_when_it_was_pinned_and_an_unpinned_one_says_nothing(
    client: TestClient,
) -> None:
    first, second, plain = _task(client, "First"), _task(client, "Second"), _task(client, "Plain")
    assert _patch(client, first, pinned=True).status_code == 200
    answer = _patch(client, second, pinned=True).json()
    assert answer["pinned"] is True and answer["pinned_at"]
    rows = {i["id"]: i for i in client.get("/api/v1/queries/find-items", headers=H).json()["items"]}
    assert rows[first]["pinned_at"] <= rows[second]["pinned_at"]
    assert "pinned_at" not in rows[plain]
    assert _patch(client, first, pinned=False).json().get("pinned_at") is None
