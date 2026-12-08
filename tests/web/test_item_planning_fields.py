"""Priority, repeat and plan can be read back wherever an item is answered, not only on its page."""

from __future__ import annotations

from typing import Any

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _task(client: TestClient) -> str:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": "Pay rent", "is_task": True}, headers=H)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _patch(client: TestClient, item_id: str, **body: Any) -> dict[str, Any]:  # noqa: F811
    r = client.patch(f"/api/v1/items/{item_id}", json=body, headers=H)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _planning(answer: dict[str, Any]) -> tuple[Any, Any, Any, Any]:
    return answer["priority"], answer["repeat"], answer["plan"], answer["plan_evening"]


def test_a_new_task_answers_no_priority_repeat_or_plan(client: TestClient) -> None:  # noqa: F811
    item_id = _task(client)
    got = client.get(f"/api/v1/items/{item_id}", headers=H).json()["item"]
    assert _planning(got) == (None, None, None, False)


def test_each_write_answers_what_it_stored_and_every_read_agrees(client: TestClient) -> None:  # noqa: F811
    item_id = _task(client)
    assert _patch(client, item_id, priority="high")["priority"] == "high"
    assert _patch(client, item_id, repeat="weekly")["repeat"] == "weeks:1"
    answer = _patch(client, item_id, plan="2030-01-02", plan_evening=True)
    expected = ("high", "weeks:1", "2030-01-02", True)
    assert _planning(answer) == expected
    assert _planning(client.get(f"/api/v1/items/{item_id}", headers=H).json()["item"]) == expected
    listed = client.get("/api/v1/queries/find-items?is_task=true&limit=10", headers=H).json()
    assert [_planning(i) for i in listed["items"] if i["id"] == item_id] == [expected]
    searched = client.get("/api/v1/queries/find-items?q=rent&limit=10&remote=off", headers=H).json()
    assert [_planning(i) for i in searched["items"] if i["id"] == item_id] == [expected]
    page = client.get(f"/api/ui/items/{item_id}/view", headers=H).json()
    assert page["repeat"] == {"rule": "weeks:1", "label": "Weekly"} and page["priority"] == "high"
    # What an item answers is what update_item takes back: writing it again changes nothing.
    again = _patch(client, item_id, repeat=answer["repeat"], plan=answer["plan"], plan_evening=True)
    assert _planning(again) == expected


def test_clearing_them_answers_null(client: TestClient) -> None:  # noqa: F811
    item_id = _task(client)
    _patch(client, item_id, priority="high", repeat="weekly", plan="2030-01-02")
    cleared = _patch(client, item_id, priority=None, repeat=None, plan=None)
    assert _planning(cleared) == (None, None, None, False)
