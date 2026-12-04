"""List and search results carry each item's tag names, so a client need not open every item."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def _client_with_tagged_items() -> tuple[TestClient, str, str]:
    svc = ItemService(adapter=FakeAdapter())

    async def _setup() -> tuple[str, str]:
        tagged = await svc.add_item(
            title="Tagged note", body="findme", is_task=False, tags=["zeta", "alpha"]
        )
        plain = await svc.add_item(title="Plain note", body="findme", is_task=False)
        return str(tagged.id), str(plain.id)

    tagged_id, plain_id = asyncio.run(_setup())
    return TestClient(create_app(service=svc)), tagged_id, plain_id


def test_find_items_lists_tag_names_sorted_and_empty_for_untagged() -> None:
    client, tagged_id, plain_id = _client_with_tagged_items()
    rows = {
        r["id"]: r for r in client.get("/api/v1/queries/find-items?compact=true").json()["items"]
    }
    assert rows[tagged_id]["tag_names"] == ["alpha", "zeta"]
    assert rows[plain_id]["tag_names"] == []
    assert len(rows[tagged_id]["tag_ids"]) == 2


def test_search_results_carry_tag_names() -> None:
    client, tagged_id, _ = _client_with_tagged_items()
    rows = {
        r["id"]: r for r in client.get("/api/v1/queries/find-items?text=findme").json()["items"]
    }
    assert rows[tagged_id]["tag_names"] == ["alpha", "zeta"]


def test_item_page_keeps_its_own_tag_names_and_the_nested_item_only_ids() -> None:
    client, tagged_id, _ = _client_with_tagged_items()
    page = client.get(f"/api/v1/items/{tagged_id}").json()
    assert page["tag_names"] == ["alpha", "zeta"]
    assert page["item"]["tag_names"] is None
    assert len(page["item"]["tag_ids"]) == 2
