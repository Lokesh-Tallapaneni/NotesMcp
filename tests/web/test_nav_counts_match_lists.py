"""Each sidebar badge counts exactly the rows the page it opens lists."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, *, task: bool = True, **extra: object) -> str:  # noqa: F811
    body = {"title": title, "is_task": task, **extra}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _counts(client: TestClient) -> dict:  # noqa: F811
    return client.get("/api/v1/nav/counts", headers=H).json()


def _listed_tasks(client: TestClient) -> int:  # noqa: F811
    return len(client.get("/api/v1/tasks/view", headers=H).json()["tasks"])


def _listed_notes(client: TestClient) -> int:  # noqa: F811
    found = client.get("/api/v1/queries/find-items?is_task=false&limit=500", headers=H).json()
    return len(found["items"])


def _snooze(client: TestClient, item: str) -> None:  # noqa: F811
    until = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    assert (
        client.patch(f"/api/v1/items/{item}", json={"snoozed_until": until}, headers=H).status_code
        == 200
    )


def test_tasks_in_an_archived_project_are_not_counted(client: TestClient) -> None:  # noqa: F811
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Old"}, headers=H
    ).json()["id"]
    _make(client, "in old project", project_id=project)
    _make(client, "free task")
    client.post(
        "/api/v1/projects/manage", json={"action": "archive", "project_id": project}, headers=H
    )
    assert _counts(client)["tasks"] == _listed_tasks(client) == 1


def test_a_snoozed_task_is_counted_because_the_tasks_page_lists_it(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "later")
    _make(client, "now")
    _snooze(client, item)
    assert _counts(client)["tasks"] == _listed_tasks(client) == 2


def test_a_snoozed_note_is_not_counted_because_the_notes_list_hides_it(
    client: TestClient,  # noqa: F811
) -> None:
    note = _make(client, "hidden note", task=False)
    _make(client, "shown note", task=False)
    _snooze(client, note)
    assert _counts(client)["notes"] == _listed_notes(client) == 1


def test_a_snoozed_overdue_task_stays_off_today_until_it_wakes(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "late and snoozed")
    due = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    client.patch(f"/api/v1/items/{item}", json={"due": due}, headers=H)
    _snooze(client, item)
    today = client.get("/api/v1/today/view", headers=H).json()
    assert _counts(client)["today"] == len(today["act_now"]) == 0


def test_an_overdue_task_that_is_not_snoozed_counts_toward_today(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "late")
    due = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    client.patch(f"/api/v1/items/{item}", json={"due": due}, headers=H)
    today = client.get("/api/v1/today/view", headers=H).json()
    assert _counts(client)["today"] == len(today["act_now"]) == 1
