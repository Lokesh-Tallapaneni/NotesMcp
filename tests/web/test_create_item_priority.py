"""Creating an item over HTTP in one call: due words, priority, repeat, key replay, log entry."""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.core.paths import UI_PREFIX
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"


def _create(client: TestClient, **body: object):  # noqa: F811
    return client.post(f"{P}/items", json=body, headers=H)


def _priority_of(client: TestClient, item_id: str) -> str | None:  # noqa: F811
    return client.get(f"{UI_PREFIX}/items/{item_id}/view", headers=H).json().get("priority")


def _ops_for(client: TestClient, item_id: str) -> list[str]:  # noqa: F811
    events = client.get(f"{P}/changes?limit=50", headers=H).json()["items"]
    return [e["op"] for e in events if e["item_id"] == item_id]


def test_a_dated_prioritised_capture_is_one_call_and_one_log_entry(client: TestClient) -> None:  # noqa: F811
    r = _create(
        client,
        title="Call Sam",
        is_task=True,
        tags=["payments"],
        due="friday",
        priority="high",
        idempotency_key="cap-1",
    )
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["is_task"] is True
    assert item["due_at"] is not None
    assert _priority_of(client, item["id"]) == "high"
    assert _ops_for(client, item["id"]) == ["add_item"]


@pytest.mark.parametrize("level", ["urgent", "high", "medium", "low"])
def test_every_level_is_accepted_without_a_key(client: TestClient, level: str) -> None:  # noqa: F811
    r = _create(client, title="t", is_task=True, priority=level)
    assert r.status_code == 201, r.text
    assert _priority_of(client, r.json()["id"]) == level


@pytest.mark.parametrize("bad", ["", "URGENT", "critical", "none"])
def test_an_invalid_priority_is_a_validation_error_and_creates_nothing(
    client: TestClient,  # noqa: F811
    bad: str,
) -> None:
    before = client.get(f"{P}/queries/find-items", params={"limit": 50}, headers=H).json()
    r = _create(client, title="should not exist", priority=bad)
    assert r.status_code == 422, r.text
    assert "priority" in r.text
    after = client.get(f"{P}/queries/find-items", params={"limit": 50}, headers=H).json()
    assert len(after["items"]) == len(before["items"])


def test_a_retry_with_the_same_key_returns_the_first_item_and_priority(client: TestClient) -> None:  # noqa: F811
    body = {"title": "milk", "is_task": True, "priority": "low", "idempotency_key": "cap-2"}
    first = _create(client, **body)
    again = _create(client, **body)
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    assert _priority_of(client, first.json()["id"]) == "low"


def test_the_same_key_with_another_priority_is_a_conflict(client: TestClient) -> None:  # noqa: F811
    _create(client, title="milk", priority="low", idempotency_key="cap-3")
    r = _create(client, title="milk", priority="high", idempotency_key="cap-3")
    assert r.status_code == 409, r.text


def test_a_create_without_a_priority_is_unchanged(client: TestClient) -> None:  # noqa: F811
    r = _create(client, title="plain", due="tomorrow")
    assert r.status_code == 201, r.text
    assert _priority_of(client, r.json()["id"]) is None
    assert r.json()["due_at"] is not None


def test_an_unknown_argument_is_still_refused(client: TestClient) -> None:  # noqa: F811
    r = _create(client, title="t", urgency="high")
    assert r.status_code == 422, r.text


def test_a_repeating_dated_capture_is_one_call_and_one_log_entry(client: TestClient) -> None:  # noqa: F811
    r = _create(
        client,
        title="Water plants",
        is_task=True,
        due="tomorrow",
        priority="low",
        repeat="every 2 days",
    )
    assert r.status_code == 201, r.text
    view = client.get(f"{UI_PREFIX}/items/{r.json()['id']}/view", headers=H).json()
    assert view["repeat"]["rule"] == "days:2"
    assert view["priority"] == "low" and view["item"]["due_at"] is not None
    assert _ops_for(client, r.json()["id"]) == ["add_item"]


@pytest.mark.parametrize(
    "body",
    [
        {"title": "a note", "is_task": False, "repeat": "daily"},
        {"title": "a task", "is_task": True, "repeat": "sometimes"},
    ],
)
def test_a_repeat_that_cannot_be_kept_names_the_field_and_creates_nothing(
    client: TestClient,  # noqa: F811
    body: dict[str, object],
) -> None:
    before = client.get(f"{P}/queries/find-items", params={"limit": 50}, headers=H).json()
    r = _create(client, **body)
    assert r.status_code == 422, r.text
    assert r.json()["details"]["field"] == "repeat"
    after = client.get(f"{P}/queries/find-items", params={"limit": 50}, headers=H).json()
    assert len(after["items"]) == len(before["items"])


def test_a_dated_create_without_is_task_is_a_task_that_shows_as_overdue(client: TestClient) -> None:  # noqa: F811
    r = _create(client, title="Renew licence", due="2020-01-01")
    assert r.status_code == 201, r.text
    assert r.json()["is_task"] is True
    late = client.get(f"{P}/queries/search", params={"q": "is:overdue"}, headers=H).json()
    assert r.json()["id"] in [i["id"] for i in late["items"]]


def test_a_repeat_without_is_task_makes_a_task(client: TestClient) -> None:  # noqa: F811
    r = _create(client, title="Water plants", repeat="every day")
    assert r.status_code == 201, r.text
    assert r.json()["is_task"] is True


def test_an_undated_create_is_still_a_note(client: TestClient) -> None:  # noqa: F811
    r = _create(client, title="Idea")
    assert r.status_code == 201, r.text
    assert r.json()["is_task"] is False


def test_a_dated_note_is_refused_and_creates_nothing(client: TestClient) -> None:  # noqa: F811
    r = _create(client, title="Dated note", is_task=False, due="tomorrow")
    assert r.status_code == 422, r.text
    assert "due" in r.text and "is_task=false" in r.text
    found = client.get(f"{P}/queries/search", params={"q": "Dated note"}, headers=H).json()
    assert found["items"] == []
