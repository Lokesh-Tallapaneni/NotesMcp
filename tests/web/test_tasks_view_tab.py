"""tasks/view?tab= answers one Tasks tab's rows from the server, and refuses an unknown tab."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def test_the_no_due_tab_lists_only_undated_tasks(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Undated", "is_task": True}, headers=H)
    client.post(
        "/api/v1/items", json={"title": "Dated", "is_task": True, "due": "tomorrow"}, headers=H
    )
    page = client.get("/api/ui/tasks/view", params={"tab": "nodue"}, headers=H).json()
    assert [t["title"] for t in page["items"]] == ["Undated"]
    assert page["total"] == page["tab_counts"]["nodue"] == 1


def test_an_unknown_tab_is_a_422_naming_it(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/ui/tasks/view", params={"tab": "later"}, headers=H)
    assert r.status_code == 422
    assert "tab" in r.text
