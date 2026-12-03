"""Feature: /api/v1/items/{id}/unsnooze — clear a snooze so the item resurfaces.

Missing before: to un-snooze an item the caller had to send a PATCH with an
unofficial ``clear_snoozed`` key which was silently discarded (endpoint has
no such field). Only workaround was snoozing with a past timestamp — which
the endpoint rightly refuses.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def test_unsnooze_clears_snoozed_until() -> None:
    svc = ItemService(adapter=FakeAdapter())

    async def _setup() -> str:
        item = await svc.add_item(title="snoozable", body="", is_task=True)
        await svc.snooze(item.id, datetime.now(UTC) + timedelta(days=1))
        # Sanity check.
        assert (await svc._adapter.get_item(item.id)).snoozed_until is not None
        return item.id

    item_id = asyncio.run(_setup())

    client = TestClient(create_app(service=svc))
    r = client.patch(f"/api/v1/items/{item_id}", json={"snoozed_until": ""})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["snoozed_until"] is None


def test_unsnooze_is_idempotent_on_never_snoozed_item() -> None:
    """No-op when the item was never snoozed — just returns the current item."""
    svc = ItemService(adapter=FakeAdapter())
    item = asyncio.run(svc.add_item(title="never snoozed", body="", is_task=True))
    client = TestClient(create_app(service=svc))
    r = client.patch(f"/api/v1/items/{item.id}", json={"snoozed_until": ""})
    assert r.status_code == 200
    assert r.json()["snoozed_until"] is None


def test_unsnoozed_item_appears_in_default_scope() -> None:
    """After unsnooze, the item shows up in default find-items reads."""
    svc = ItemService(adapter=FakeAdapter())

    async def _setup() -> str:
        item = await svc.add_item(title="wake me up", body="", is_task=True)
        await svc.snooze(item.id, datetime.now(UTC) + timedelta(days=30))
        return item.id

    item_id = asyncio.run(_setup())
    client = TestClient(create_app(service=svc))

    # Before unsnooze: item is hidden from the default scope.
    r1 = client.get("/api/v1/queries/find-items")
    assert r1.status_code == 200
    assert item_id not in {row["id"] for row in r1.json()["items"]}

    client.patch(f"/api/v1/items/{item_id}", json={"snoozed_until": ""})

    # After unsnooze: item is back.
    r2 = client.get("/api/v1/queries/find-items")
    assert item_id in {row["id"] for row in r2.json()["items"]}


def test_unsnooze_missing_item_404s() -> None:
    svc = ItemService(adapter=FakeAdapter())
    client = TestClient(create_app(service=svc))
    r = client.post("/api/v1/items/01ZZZZZZZZZZZZZZZZZZZZZZZZ/unsnooze")
    assert r.status_code == 404
