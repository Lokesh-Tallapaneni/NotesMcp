"""Search, the task list and the badges agree on what overdue means: the due DAY has passed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _task(client: TestClient, title: str, due: datetime | None) -> str:  # noqa: F811
    item = str(
        client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H).json()["id"]
    )
    if due is not None:
        client.patch(f"/api/v1/items/{item}", json={"due": due.isoformat()}, headers=H)
    return item


def _overdue_titles(client: TestClient) -> set[str]:  # noqa: F811
    query = urlencode({"text": "is:overdue", "limit": 50})
    found = client.get(f"/api/v1/queries/find-items?{query}", headers=H).json()["items"]
    return {item["title"] for item in found}


def _statuses(client: TestClient) -> dict[str, str]:  # noqa: F811
    tasks = client.get("/api/v1/tasks/view", headers=H).json()["items"]
    return {t["title"]: t["status"] for t in tasks}


def test_a_task_due_yesterday_is_overdue_everywhere(client: TestClient) -> None:  # noqa: F811
    _task(client, "late", datetime.now(UTC) - timedelta(days=1, hours=2))
    assert _overdue_titles(client) == {"late"}
    assert _statuses(client)["late"] == "overdue"


def test_a_task_due_earlier_today_is_not_overdue_in_search_or_the_list(
    client: TestClient,  # noqa: F811
) -> None:
    start_of_day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    _task(client, "today", start_of_day + timedelta(minutes=1))
    assert _overdue_titles(client) == set()
    assert _statuses(client)["today"] != "overdue"


def test_undated_future_and_finished_tasks_are_never_overdue(client: TestClient) -> None:  # noqa: F811
    _task(client, "undated", None)
    _task(client, "future", datetime.now(UTC) + timedelta(days=3))
    done = _task(client, "finished", datetime.now(UTC) - timedelta(days=4))
    client.patch(f"/api/v1/items/{done}", json={"done": True}, headers=H)
    assert _overdue_titles(client) == set()
