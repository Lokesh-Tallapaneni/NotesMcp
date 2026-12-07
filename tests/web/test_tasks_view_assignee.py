"""The Tasks payload says which tasks are assigned to the user."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def test_tasks_carry_their_assigned_to_me_flag(client: TestClient) -> None:  # noqa: F811
    cache = client.app.state.service.cache
    for item_id, mine in (
        ("01ASSIGN000000000000000A1", True),
        ("01ASSIGN000000000000000B2", False),
    ):
        asyncio.run(
            cache.upsert_item(
                id=item_id,
                source="azure",
                external_id=item_id[-2:],
                title="Mine" if mine else "Theirs",
                is_task=True,
                assigned_to_me=mine,
            )
        )
    tasks = client.get("/api/ui/tasks/view", headers=H).json()["items"]
    assert {t["title"]: t["assigned_to_me"] for t in tasks} == {"Mine": True, "Theirs": False}


def test_a_local_task_is_not_assigned_to_me(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Local", "is_task": True}, headers=H)
    tasks = client.get("/api/ui/tasks/view", headers=H).json()["items"]
    assert tasks[0]["assigned_to_me"] is False
