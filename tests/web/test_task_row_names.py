"""A task row names a fact the way ItemResponse does."""

from __future__ import annotations

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def test_task_rows_use_the_item_field_names(client) -> None:  # noqa: F811
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Home"}, headers=H
    ).json()
    made = client.post(
        "/api/v1/items",
        json={"title": "Pay rent", "is_task": True, "project_id": project["id"], "tags": ["bills"]},
        headers=H,
    ).json()
    item_keys = set(made)
    [row] = client.get("/api/v1/tasks/view", headers=H).json()["items"]
    assert row["tag_names"] == ["bills"] and row["project_name"] == "Home"
    assert row["project_id"] == project["id"]
    assert "tags" not in row and "project" not in row
    shared = {"id", "title", "due_at", "done", "project_id", "source", "assignee", "updated_at"}
    assert shared <= set(row) and shared <= item_keys
