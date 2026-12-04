"""find-items?with_status=true returns each task's status with the list: no second call."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, *, is_task: bool = True, **extra: object) -> str:  # noqa: F811
    body = {"title": title, "is_task": is_task, **extra}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _find(client: TestClient, **params: object) -> dict[str, Any]:  # noqa: F811
    r = client.get("/api/v1/queries/find-items", params={"limit": 500, **params}, headers=H)
    assert r.status_code == 200, r.text
    page: dict[str, Any] = r.json()
    return page


def test_the_statuses_match_what_the_statuses_endpoint_answers(client: TestClient) -> None:  # noqa: F811
    late, blocker, blocked, plain = (
        _make(client, n) for n in ("late", "blocker", "blocked", "plain")
    )
    due = (datetime.now(UTC) - timedelta(days=4)).isoformat()
    client.patch(f"/api/v1/items/{late}", json={"due": due}, headers=H)
    client.post(
        "/api/v1/dependencies/manage",
        json={"action": "add", "blocker_id": blocker, "blocked_id": blocked},
        headers=H,
    )
    page = _find(client, with_status="true", is_task="true")
    ids = [i["id"] for i in page["items"]]
    separate = client.get("/api/v1/tasks/statuses", params={"ids": ",".join(ids)}, headers=H).json()
    assert page["statuses"] == separate
    assert page["statuses"][late]["status"] == "overdue"
    assert page["statuses"][blocked]["status"] == "waiting"
    assert page["statuses"][plain]["status"] == "open"


def test_without_the_flag_there_are_no_statuses(client: TestClient) -> None:  # noqa: F811
    _make(client, "a task")
    assert _find(client)["statuses"] is None


def test_notes_have_no_status(client: TestClient) -> None:  # noqa: F811
    note = _make(client, "a note", is_task=False)
    task = _make(client, "a task")
    statuses = _find(client, with_status="true")["statuses"]
    assert list(statuses) == [task] and note not in statuses


def test_a_list_longer_than_the_statuses_request_cap_still_gets_every_status(
    client: TestClient,  # noqa: F811
) -> None:
    ids = {_make(client, f"task {n}") for n in range(130)}
    assert set(_find(client, with_status="true", is_task="true")["statuses"]) == ids


def test_each_page_carries_the_statuses_of_its_own_items(client: TestClient) -> None:  # noqa: F811
    for n in range(5):
        _make(client, f"task {n}")
    order = {"with_status": "true", "limit": 2, "order_by": "created", "order": "asc"}
    first = _find(client, **order)
    second = _find(client, **order, cursor=first["next_cursor"])
    first_ids = {i["id"] for i in first["items"]}
    second_ids = {i["id"] for i in second["items"]}
    assert set(first["statuses"]) == first_ids
    assert set(second["statuses"]) == second_ids and first_ids.isdisjoint(second_ids)


def _single_source_client() -> TestClient:
    svc = ItemService(adapter=FakeAdapter())
    asyncio.run(svc.add_item(title="A task", is_task=True))
    return TestClient(create_app(service=svc))


def test_find_items_still_works_without_the_aggregator() -> None:
    page = _find(_single_source_client())
    assert [i["title"] for i in page["items"]] == ["A task"] and page["statuses"] is None


def test_asking_for_statuses_without_the_aggregator_is_the_same_clear_error_as_tasks_statuses() -> (
    None
):
    single = _single_source_client()
    flagged = single.get("/api/v1/queries/find-items", params={"with_status": "true"}, headers=H)
    separate = single.get("/api/v1/tasks/statuses", params={"ids": "x"}, headers=H)
    assert flagged.status_code == separate.status_code == 400
    assert flagged.json()["code"] == separate.json()["code"] == "not_aggregator"
