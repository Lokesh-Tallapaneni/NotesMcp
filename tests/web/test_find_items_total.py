"""find-items counts every match on request, so a client can page notes past any cap."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _notes(client: TestClient, n: int) -> None:  # noqa: F811
    for i in range(n):
        client.post("/api/v1/items", json={"title": f"note {i}", "is_task": False}, headers=H)


def test_with_total_counts_every_match_and_pages_reach_the_end(client) -> None:  # noqa: F811
    _notes(client, 7)
    client.post("/api/v1/items", json={"title": "a task", "is_task": True}, headers=H)
    url = "/api/v1/queries/find-items?is_task=false&compact=true&limit=3&with_total=true"
    seen: list[str] = []
    page = client.get(url).json()
    while True:
        assert page["total"] == 7
        seen += [i["title"] for i in page["items"]]
        if page["next_cursor"] is None:
            break
        page = client.get(url, params={"cursor": page["next_cursor"]}).json()
    assert sorted(seen) == sorted(f"note {i}" for i in range(7))


def test_without_with_total_the_total_stays_empty(client) -> None:  # noqa: F811
    _notes(client, 2)
    page = client.get("/api/v1/queries/find-items?is_task=false&limit=1").json()
    assert page["total"] is None and page["next_cursor"] is not None
