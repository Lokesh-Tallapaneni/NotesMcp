"""N5: the agent's today query includes tasks the person planned for today."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

HEADERS = {"X-Requested-With": "NotesMCP"}


def _task(client: TestClient, title: str, **body: object) -> str:  # noqa: F811
    made = client.post(
        "/api/v1/items", json={"title": title, "is_task": True, **body}, headers=HEADERS
    )
    return str(made.json()["id"])


def _titles(client: TestClient, bucket: str) -> list[str]:  # noqa: F811
    return [i["title"] for i in client.get("/api/v1/queries/agent-context").json()[bucket]]


def test_a_task_planned_for_today_is_in_planned_today(client: TestClient) -> None:  # noqa: F811
    item = _task(client, "Planned only")
    planned = client.patch(f"/api/v1/items/{item}", json={"plan": "today"}, headers=HEADERS)
    assert planned.status_code == 200
    assert _titles(client, "planned_today") == ["Planned only"]
    body = client.get("/api/v1/queries/agent-context").json()
    assert body["totals"]["planned_today"] == 1
    assert body["truncated"]["planned_today"] is False


def test_an_unplanned_task_is_not(client: TestClient) -> None:  # noqa: F811
    _task(client, "No plan")
    assert _titles(client, "planned_today") == []


def test_a_planned_task_that_is_also_due_today_is_listed_once(client: TestClient) -> None:  # noqa: F811
    due = client.post(
        "/api/v1/items",
        json={"title": "Due and planned", "is_task": True, "due": "today"},
        headers=HEADERS,
    ).json()["id"]
    client.patch(f"/api/v1/items/{due}", json={"plan": "today"}, headers=HEADERS)
    body = client.get("/api/v1/queries/agent-context").json()
    names = [i["title"] for b in ("overdue", "due_today", "planned_today") for i in body[b]]
    assert names.count("Due and planned") == 1


def test_a_done_task_leaves_the_planned_bucket(client: TestClient) -> None:  # noqa: F811
    item = _task(client, "Finished")
    client.patch(f"/api/v1/items/{item}", json={"plan": "today"}, headers=HEADERS)
    client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=HEADERS)
    assert _titles(client, "planned_today") == []


def test_a_plan_for_tomorrow_is_not_in_today(client: TestClient) -> None:  # noqa: F811
    item = _task(client, "Tomorrow's")
    client.patch(f"/api/v1/items/{item}", json={"plan": "tomorrow"}, headers=HEADERS)
    assert _titles(client, "planned_today") == []
