"""The Archive page reads archived items with one filter instead of paging through everything."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.core.ids import as_item_id

HEADERS = {"X-Requested-With": "NotesMCP"}


def _find(client: TestClient, query: str) -> dict:
    return client.get(f"/api/v1/queries/find-items?{query}", headers=HEADERS).json()


def test_archived_only_pages_through_just_the_archived_items(client: TestClient) -> None:
    ids = [
        client.post("/api/v1/items", json={"title": f"item {n}"}, headers=HEADERS).json()["id"]
        for n in range(12)
    ]
    agg = client.app.state.service
    archived = set(ids[1::3])
    for item_id in archived:
        asyncio.run(agg.archive_item(as_item_id(item_id)))
    seen: list[str] = []
    page = _find(client, "archived_only=true&order_by=updated&limit=2")
    seen += [i["id"] for i in page["items"]]
    while page["next_cursor"]:
        page = _find(
            client, f"archived_only=true&order_by=updated&limit=2&cursor={page['next_cursor']}"
        )
        seen += [i["id"] for i in page["items"]]
    assert sorted(seen) == sorted(archived) and len(seen) == len(archived)
    assert all(i["archived"] for i in _find(client, "archived_only=true&limit=50")["items"])
    live = {i["id"] for i in _find(client, "limit=50")["items"]}
    assert live == set(ids) - archived


def test_the_archive_page_asks_for_archived_rows_only() -> None:
    from pathlib import Path

    js = (
        Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "archive.js"
    ).read_text(encoding="utf-8")
    assert "archived_only=true" in js
    assert "i.archived; });\n" not in js.split("findItemsPager", 1)[1].split("\n", 1)[0]
