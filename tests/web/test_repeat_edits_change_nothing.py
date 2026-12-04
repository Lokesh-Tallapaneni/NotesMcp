"""Doing something that is already done changes nothing and leaves no history row."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _task(client: TestClient) -> str:  # noqa: F811
    return str(
        client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()["id"]
    )


def _view(client: TestClient, item: str) -> dict:  # noqa: F811
    view = client.get(f"/api/v1/items/{item}/view", headers=H).json()
    return view.get("item", view)


def _history_ops(client: TestClient, item: str) -> list[str]:  # noqa: F811
    rows = client.get(f"/api/v1/items/{item}/history", headers=H).json()
    changes = rows.get("changes", rows.get("history", rows))
    return [c["op"] for c in changes]


def test_completing_a_done_task_again_keeps_the_first_done_time(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    first = _view(client, item)["done_at"]
    again = client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    assert again.status_code == 200
    assert _view(client, item)["done_at"] == first


def test_the_second_completion_adds_no_history_row(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    assert _history_ops(client, item).count("mark_done") == 1


def test_setting_the_same_title_adds_no_history_row(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "t"}, headers=H)
    assert "update_item" not in _history_ops(client, item)


def test_a_real_change_is_still_recorded(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    client.patch(f"/api/v1/items/{item}", json={"title": "new title"}, headers=H)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    ops = _history_ops(client, item)
    assert "update_item" in ops and "mark_done" in ops


def test_reopening_and_completing_again_records_both(client: TestClient) -> None:  # noqa: F811
    item = _task(client)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    client.patch(f"/api/v1/items/{item}", json={"done": False}, headers=H)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    ops = _history_ops(client, item)
    assert ops.count("mark_done") == 2 and ops.count("mark_undone") == 1


def test_a_done_task_that_woke_from_a_snooze_is_listed_as_done(client: TestClient) -> None:  # noqa: F811
    from datetime import UTC, datetime, timedelta

    item = _task(client)
    until = (datetime.now(UTC) + timedelta(seconds=30)).isoformat()
    client.patch(f"/api/v1/items/{item}", json={"snoozed_until": until}, headers=H)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H)
    back = client.get("/api/v1/today/view", headers=H).json()["back_from_snooze"]
    row = next((r for r in back if r["id"] == item), None)
    assert row is not None and row["done"] is True


def test_an_open_task_that_woke_from_a_snooze_is_listed_as_not_done(client: TestClient) -> None:  # noqa: F811
    from datetime import UTC, datetime, timedelta

    item = _task(client)
    until = (datetime.now(UTC) + timedelta(seconds=30)).isoformat()
    client.patch(f"/api/v1/items/{item}", json={"snoozed_until": until}, headers=H)
    back = client.get("/api/v1/today/view", headers=H).json()["back_from_snooze"]
    row = next((r for r in back if r["id"] == item), None)
    assert row is not None and row["done"] is False
