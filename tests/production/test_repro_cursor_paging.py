"""Reproduction for production-deployment-plan P16: offset paging skips or repeats rows while
other sessions write; keyset cursors return each item exactly once."""

from __future__ import annotations

import pytest
from veloce import TestClient

HEADERS = {"X-Requested-With": "NotesMCP"}
TOTAL = 30
PAGE = 10


def _seed(client: TestClient) -> list[str]:
    ids = []
    for i in range(TOTAL):
        r = client.post("/api/v1/items", json={"title": f"item {i:02d}"}, headers=HEADERS)
        ids.append(r.json()["id"])
    return ids


def _find(client: TestClient, **params: object) -> dict:
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/api/v1/queries/find-items?{query}", headers=HEADERS).json()


def _touch(client: TestClient, item_id: str) -> None:
    client.patch(
        f"/api/v1/items/{item_id}", json={"body": "edited by another agent"}, headers=HEADERS
    )


def test_p16_offset_paging_repeats_rows_when_items_change_between_pages(
    client: TestClient,
) -> None:
    """Documents the defect that the cursor fixes (offset keeps working, it just is not safe)."""
    _seed(client)
    first = _find(client, limit=PAGE, offset=0)
    for i in range(3):  # other sessions add notes while we are between pages
        client.post("/api/v1/items", json={"title": f"late {i}"}, headers=HEADERS)
    second = _find(client, limit=PAGE, offset=first["next_offset"])
    repeated = {i["id"] for i in first["items"]} & {i["id"] for i in second["items"]}
    assert repeated, "expected the shifted window to repeat rows with offset paging"


def test_p16_cursor_paging_returns_each_item_exactly_once_despite_concurrent_edits(
    client: TestClient,
) -> None:
    ids = _seed(client)
    seen: list[str] = []
    cursor: str | None = None
    edited = False
    while True:
        page = _find(client, limit=PAGE, **({"cursor": cursor} if cursor else {}))
        seen.extend(i["id"] for i in page["items"])
        if not edited:
            for item in page["items"][:3]:
                _touch(client, item["id"])
            for i in range(3):
                client.post("/api/v1/items", json={"title": f"late {i}"}, headers=HEADERS)
            edited = True
        if not page["truncated"]:
            break
        cursor = page["next_cursor"]
        assert cursor
    assert len(seen) == len(set(seen)), "an item was returned twice"
    assert set(ids) <= set(seen), "an item was skipped"


@pytest.mark.parametrize(
    ("order_by", "order"),
    [("created", "asc"), ("created", "desc"), ("title", "asc"), ("title", "desc"), ("due", "asc")],
)
def test_p16_cursor_works_for_every_ordering(client: TestClient, order_by: str, order: str) -> None:
    ids = _seed(client)
    seen: list[str] = []
    cursor = None
    for _ in range(10):
        extra = {"cursor": cursor} if cursor else {}
        page = _find(client, limit=PAGE, order_by=order_by, order=order, **extra)
        seen.extend(i["id"] for i in page["items"])
        if not page["truncated"]:
            break
        cursor = page["next_cursor"]
    assert len(seen) == TOTAL and set(seen) == set(ids)


def test_p16_truncated_is_exact_when_the_last_page_is_full(client: TestClient) -> None:
    for i in range(PAGE):
        client.post("/api/v1/items", json={"title": f"x{i}"}, headers=HEADERS)
    page = _find(client, limit=PAGE)
    assert len(page["items"]) == PAGE
    assert page["truncated"] is False and page["next_cursor"] is None
    assert "has_more" not in page


def test_p16_cursor_for_a_different_ordering_is_rejected(client: TestClient) -> None:
    _seed(client)
    page = _find(client, limit=5, order_by="created", order="asc")
    r = client.get(
        f"/api/v1/queries/find-items?limit=5&order_by=title&order=asc&cursor={page['next_cursor']}",
        headers=HEADERS,
    )
    assert r.status_code == 422
    assert (
        client.get("/api/v1/queries/find-items?cursor=not-a-cursor", headers=HEADERS).status_code
        == 422
    )
