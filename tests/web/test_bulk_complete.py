"""Completing in bulk finishes the tasks it can and reports why it skipped the rest."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, *, task: bool = True) -> str:  # noqa: F811
    body = {"title": title, "is_task": task}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _done(client: TestClient, item_id: str) -> bool:  # noqa: F811
    view = client.get(f"/api/ui/items/{item_id}/view", headers=H).json()
    return bool(view.get("item", view)["done"])


def _complete_all(client: TestClient, query: dict[str, object]):  # noqa: F811
    return client.post("/api/v1/items/bulk", json={"action": "complete", "query": query}, headers=H)


def test_a_note_in_the_set_is_skipped_and_every_task_is_still_completed(
    client: TestClient,  # noqa: F811
) -> None:
    first = _make(client, "task one")
    note = _make(client, "just a note", task=False)
    second = _make(client, "task two")
    response = _complete_all(client, {})
    assert response.status_code == 200
    body = response.json()
    assert (body["matched"], body["applied"], body["skipped"]) == (3, 2, 1)
    refused = [r for r in body["results"] if not r["ok"]]
    assert [(r["id"], r["source"], r["error"]["code"]) for r in refused] == [
        (note, "local", "not_a_task")
    ]
    assert _done(client, first) and _done(client, second)
    assert not _done(client, note)


def test_a_set_of_only_notes_completes_nothing_and_is_not_an_error(
    client: TestClient,  # noqa: F811
) -> None:
    _make(client, "note a", task=False)
    _make(client, "note b", task=False)
    response = _complete_all(client, {"is_task": False})
    assert response.status_code == 200
    assert response.json()["applied"] == 0
    assert response.json()["skipped"] == 2


def test_a_blocked_task_is_still_skipped_as_blocked(client: TestClient) -> None:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    blocker = _make(client, "open blocker outside the project")
    blocked = str(
        client.post(
            "/api/v1/items",
            json={"title": "blocked", "is_task": True, "project_id": project},
            headers=H,
        ).json()["id"]
    )
    added = client.post(
        "/api/v1/links",
        json={"from_item_id": blocker, "to_item_id": blocked, "link_type": "blocks"},
        headers=H,
    )
    assert added.status_code == 201
    body = _complete_all(client, {"project_id": project}).json()
    reasons = {r["id"]: r["error"]["code"] for r in body["results"] if not r["ok"]}
    assert reasons == {blocked: "blocked_by_dependencies"}
    assert not _done(client, blocked)


def test_completing_a_repeating_task_says_when_its_next_copy_is_due(
    client: TestClient,  # noqa: F811
) -> None:
    plain = _make(client, "Buy milk")
    repeating = _make(client, "Water plants")
    patched = client.patch(f"/api/v1/items/{repeating}", json={"repeat": "daily"}, headers=H)
    assert patched.status_code == 200, patched.text
    body = client.post(
        "/api/v1/items/bulk",
        json={"action": "complete", "ids": [plain, repeating]},
        headers=H,
    ).json()
    by_id = {r["id"]: r for r in body["results"]}
    assert "next_due" not in by_id[plain] or by_id[plain]["next_due"] is None
    open_tasks = client.get(
        "/api/v1/queries/find-items", params={"is_task": "true", "done": "false"}, headers=H
    ).json()["items"]
    next_copy = [t for t in open_tasks if t["title"] == "Water plants"]
    assert len(next_copy) == 1 and next_copy[0]["due_at"]
    assert by_id[repeating]["next_due"] == next_copy[0]["due_at"]
