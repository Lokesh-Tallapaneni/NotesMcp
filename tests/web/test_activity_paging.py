"""The change log pages by keyset: a write between pages repeats and skips nothing (B-B2)."""

from __future__ import annotations

from typing import Any

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _page(client: TestClient, cursor: str | None = None) -> dict[str, Any]:  # noqa: F811
    params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
    response = client.get("/api/v1/changes", params=params, headers=H)
    assert response.status_code == 200, response.text
    return dict(response.json())


def test_a_write_between_pages_repeats_and_skips_nothing(client: TestClient) -> None:  # noqa: F811
    made = [
        client.post("/api/v1/items", json={"title": f"Heron {n}"}, headers=H).json()["id"]
        for n in range(5)
    ]
    page = _page(client)
    seen = [e["id"] for e in page["items"]]
    created = {e["item_id"] for e in page["items"]}
    # Newer activity lands on top of the feed; it must not push a read row onto the next page.
    client.post("/api/v1/items", json={"title": "Heron new"}, headers=H)
    while page["next_cursor"]:
        page = _page(client, page["next_cursor"])
        seen += [e["id"] for e in page["items"]]
        created |= {e["item_id"] for e in page["items"]}
    assert len(seen) == len(set(seen))
    assert set(made) <= created


def test_a_cursor_from_another_list_is_refused(client: TestClient) -> None:  # noqa: F811
    for title in ("a", "b"):
        client.post("/api/v1/items", json={"title": title}, headers=H)
    other = client.get("/api/v1/queries/find-items?limit=1", headers=H).json()["next_cursor"]
    assert other
    response = client.get("/api/v1/changes", params={"cursor": other}, headers=H)
    assert response.status_code == 422
