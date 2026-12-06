"""GET /api/v1/tasks/view hides finished tasks unless include_done is set."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _titles(client: TestClient, **params: str) -> set[str]:  # noqa: F811
    data = client.get("/api/v1/tasks/view", params=params, headers=H).json()
    return {t["title"] for t in data["items"]}


def _seed(client: TestClient) -> None:  # noqa: F811
    for title in ("Open one", "Finished one"):
        made = client.post(
            "/api/v1/items", json={"title": title, "is_task": True}, headers=H
        ).json()["id"]
        if title == "Finished one":
            client.patch(f"/api/v1/items/{made}", json={"done": True}, headers=H)


def test_finished_tasks_are_hidden_by_default(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    assert _titles(client) == {"Open one"}


def test_include_done_lists_them_with_the_done_status(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    data = client.get("/api/v1/tasks/view", params={"include_done": "true"}, headers=H).json()
    by_title = {t["title"]: t for t in data["items"]}
    assert set(by_title) == {"Open one", "Finished one"}
    assert by_title["Finished one"]["status"] == "done" and by_title["Finished one"]["done"] is True
    assert data["done_total"] == 1
