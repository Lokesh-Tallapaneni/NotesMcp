"""Bulk assign, priority, plan and pin: one request for many items, with the value before each."""

from __future__ import annotations

from typing import Any

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, **fields: Any) -> str:  # noqa: F811
    response = client.post("/api/v1/items", json={"title": title, **fields}, headers=H)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _bulk(client: TestClient, **body: Any) -> dict[str, Any]:  # noqa: F811
    response = client.post("/api/v1/bulk/apply", json=body, headers=H)
    assert response.status_code == 200, response.text
    return dict(response.json())


def _item(client: TestClient, item_id: str) -> dict[str, Any]:  # noqa: F811
    return dict(client.get(f"/api/v1/items/{item_id}", headers=H).json()["item"])


def _previous(out: dict[str, Any]) -> list[Any]:
    return [r["previous"] for r in out["results"]]


def test_assign_sets_each_and_says_who_had_it(client: TestClient) -> None:  # noqa: F811
    a = _make(client, "a", is_task=True)
    b = _make(client, "b", is_task=True)
    client.patch(f"/api/v1/items/{a}", json={"assignee": "Sam"}, headers=H)
    out = _bulk(client, action="assign", ids=[a, b], assignee="Ana")
    assert out["applied"] == 2 and _previous(out) == [{"assignee": "Sam"}, {"assignee": None}]
    assert _item(client, a)["assignee"] == "Ana" and _item(client, b)["assignee"] == "Ana"
    cleared = _bulk(client, action="assign", ids=[a], assignee=None)
    assert cleared["applied"] == 1 and _item(client, a)["assignee"] is None


def test_set_priority_and_put_it_back(client: TestClient) -> None:  # noqa: F811
    a = _make(client, "a", is_task=True)
    b = _make(client, "b", is_task=True)
    client.patch(f"/api/v1/items/{a}", json={"priority": "low"}, headers=H)
    out = _bulk(client, action="set_priority", ids=[a, b], priority="urgent")
    assert _previous(out) == [{"priority": "low"}, {"priority": None}]
    assert {_item(client, i)["priority"] for i in (a, b)} == {"urgent"}
    _bulk(client, action="set_priority", ids=[b], priority=None)
    assert _item(client, b)["priority"] is None


def test_plan_takes_open_tasks_only(client: TestClient) -> None:  # noqa: F811
    task = _make(client, "task", is_task=True)
    note = _make(client, "note")
    done = _make(client, "done", is_task=True)
    client.patch(f"/api/v1/items/{done}", json={"done": True}, headers=H)
    out = _bulk(client, action="plan", ids=[task, note, done], plan="today", plan_evening=True)
    by_id = {r["id"]: r for r in out["results"]}
    assert by_id[task]["ok"] and by_id[task]["previous"] == {"plan": None, "plan_evening": False}
    assert by_id[note]["error"]["code"] == "not_a_task" and by_id[done]["error"]["code"] == "done"
    planned = _item(client, task)
    assert planned["plan"] is not None and planned["plan_evening"] is True
    undone = _bulk(client, action="plan", ids=[task], plan=None)
    assert undone["results"][0]["previous"]["plan_evening"] is True
    assert _item(client, task)["plan"] is None


def test_pin_and_unpin_say_whether_it_was_pinned(client: TestClient) -> None:  # noqa: F811
    a, b = _make(client, "a"), _make(client, "b")
    client.patch(f"/api/v1/items/{a}", json={"pinned": True}, headers=H)
    out = _bulk(client, action="pin", ids=[a, b])
    assert _previous(out) == [{"pinned": True}, {"pinned": False}]
    assert _item(client, b)["pinned"] is True
    _bulk(client, action="unpin", ids=[a, b])
    assert not _item(client, a)["pinned"] and not _item(client, b)["pinned"]


@pytest.mark.parametrize(
    ("action", "field"),
    [("assign", "assignee"), ("set_priority", "priority"), ("plan", "plan"), ("set_due", "due")],
)
def test_a_forgotten_field_never_clears_every_item(
    client: TestClient,  # noqa: F811
    action: str,
    field: str,
) -> None:
    a = _make(client, "a", is_task=True)
    r = client.post("/api/v1/bulk/apply", json={"action": action, "ids": [a]}, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == field


def test_a_bad_priority_is_refused_once(client: TestClient) -> None:  # noqa: F811
    a = _make(client, "a", is_task=True)
    body = {"action": "set_priority", "ids": [a], "priority": "huge"}
    r = client.post("/api/v1/bulk/apply", json=body, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "priority"


def test_the_old_tag_field_names_are_gone(client: TestClient) -> None:  # noqa: F811
    a = _make(client, "a", is_task=True)
    body = {"action": "tag", "ids": [a], "add": ["x"]}
    r = client.post("/api/v1/bulk/apply", json=body, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "add"
