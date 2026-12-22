"""A note can never be finished, so it cannot hold a task back."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, *, task: bool) -> str:  # noqa: F811
    body = {"title": title, "is_task": task}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _depend(client: TestClient, blocker: str, blocked: str):  # noqa: F811
    body = {"from_item_id": blocker, "to_item_id": blocked, "link_type": "blocks"}
    return client.post("/api/v1/links", json={**body}, headers=H)


def test_a_note_cannot_be_made_a_blocker_and_the_reason_says_what_to_do(
    client: TestClient,  # noqa: F811
) -> None:
    note = _make(client, "just a note", task=False)
    task = _make(client, "the task", task=True)
    response = _depend(client, note, task)
    assert response.status_code == 422
    assert "Turn it into a task" in response.json()["details"]["reason"]
    # A full sentence is shown as it is, never behind the wire name of the field.
    assert response.json()["message"].startswith("A note cannot block a task")


def test_a_task_can_still_block_another_task(client: TestClient) -> None:  # noqa: F811
    blocker = _make(client, "first", task=True)
    task = _make(client, "second", task=True)
    assert _depend(client, blocker, task).status_code == 201
    refused = client.patch(f"/api/v1/items/{task}", json={"done": True}, headers=H)
    assert refused.status_code == 409


def test_a_note_blocker_that_already_exists_does_not_stop_completion(
    client: TestClient,  # noqa: F811
) -> None:
    note = _make(client, "was a task", task=True)
    task = _make(client, "the task", task=True)
    assert _depend(client, note, task).status_code == 201
    client.patch(f"/api/v1/items/{note}", json={"is_task": False}, headers=H)
    assert client.patch(f"/api/v1/items/{task}", json={"done": True}, headers=H).status_code == 200
