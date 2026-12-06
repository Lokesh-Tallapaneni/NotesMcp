"""The tag list is ordered busiest first across all pages, not only within each page."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
PAGE = 200


def _fill(client: TestClient, count: int) -> None:  # noqa: F811
    for number in range(count):
        client.post(
            "/api/v1/tags/manage", json={"action": "create", "name": f"tag-{number:04d}"}, headers=H
        )


def _page(client: TestClient, cursor: str | None = None) -> dict:  # noqa: F811
    params = {"cursor": cursor} if cursor else {}
    return client.get("/api/v1/tags", params=params, headers=H).json()


def test_the_busiest_tag_is_first_even_when_its_name_sorts_last(client: TestClient) -> None:  # noqa: F811
    _fill(client, PAGE + 5)
    for number in range(3):
        body = {"title": f"item {number}", "is_task": True, "tags": ["zzz-busiest"]}
        client.post("/api/v1/items", json=body, headers=H)
    first = _page(client)
    top = first["items"][0]
    assert (top["name"], top["item_count"]) == ("zzz-busiest", 3) and top["id"]


def test_counts_never_increase_down_the_list_across_the_page_boundary(client: TestClient) -> None:  # noqa: F811
    _fill(client, PAGE + 5)
    client.post(
        "/api/v1/items", json={"title": "x", "is_task": True, "tags": ["zzz-one"]}, headers=H
    )
    first, second = _page(client), None
    assert first["next_cursor"] is not None
    second = _page(client, first["next_cursor"])
    counts = [t["item_count"] for t in first["items"] + second["items"]]
    assert counts == sorted(counts, reverse=True)
    assert len(first["items"]) + len(second["items"]) == first["total"]


def test_a_short_list_is_one_page_with_no_next_cursor(client: TestClient) -> None:  # noqa: F811
    _fill(client, 3)
    page = _page(client)
    assert page["next_cursor"] is None
    assert len(page["items"]) == 3
