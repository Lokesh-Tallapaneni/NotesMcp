"""Feature: /api/v1/items/{id}/duplicate — clone an item into a fresh local copy.

Missing before: users had to hand-recreate a similar item every time — no
template pattern, no "make another one of these" shortcut.
"""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def test_duplicate_copies_editable_fields() -> None:
    svc = ItemService(adapter=FakeAdapter())

    async def _setup() -> str:
        project = await svc.create_project(name="Ship it")
        original = await svc.add_item(
            title="Original recurring chore",
            body="# steps\n\n1. do the thing\n2. verify",
            tags=["chore", "weekly"],
            is_task=True,
            project_id=project.id,
        )
        return original.id

    original_id = asyncio.run(_setup())

    client = TestClient(create_app(service=svc))
    r = client.post(f"/api/v1/items/{original_id}/duplicate")
    assert r.status_code == 200, r.text
    new_item = r.json()

    assert new_item["id"] != original_id
    assert new_item["title"] == "Original recurring chore (copy)"
    assert "1. do the thing" in new_item["body"]
    assert new_item["is_task"] is True
    assert len(new_item["tag_ids"]) == 2
    assert new_item["project_id"] is not None
    # NOT copied — the duplicate starts fresh:
    assert new_item["done"] is False
    assert new_item["done_at"] is None
    assert new_item["due_at"] is None
    assert new_item["snoozed_until"] is None


def test_duplicate_respects_custom_title_suffix() -> None:
    svc = ItemService(adapter=FakeAdapter())
    original = asyncio.run(svc.add_item(title="Weekly review", body="", is_task=True))
    client = TestClient(create_app(service=svc))
    r = client.post(
        f"/api/v1/items/{original.id}/duplicate",
        json={"title_suffix": " · 2026-08-23"},
    )
    assert r.status_code == 200
    assert r.json()["title"] == "Weekly review · 2026-08-23"


def test_duplicate_of_missing_item_404s() -> None:
    svc = ItemService(adapter=FakeAdapter())
    client = TestClient(create_app(service=svc))
    r = client.post("/api/v1/items/01ZZZZZZZZZZZZZZZZZZZZZZZZ/duplicate")
    assert r.status_code == 404


def test_duplicate_does_not_share_dependencies() -> None:
    """A clone must start with no blockers even if the original has some."""
    svc = ItemService(adapter=FakeAdapter())

    async def _setup() -> tuple[str, str]:
        blocker = await svc.add_item(title="blocker", body="")
        target = await svc.add_item(title="target", body="")
        await svc.add_dependency(blocker.id, target.id)
        return target.id, blocker.id

    target_id, blocker_id = asyncio.run(_setup())
    client = TestClient(create_app(service=svc))
    r = client.post(f"/api/v1/items/{target_id}/duplicate")
    assert r.status_code == 200
    new_id = r.json()["id"]

    # Fetch view for the clone — it should have zero blockers.
    async def _blockers_for(iid: str) -> tuple[str, ...]:
        view = await svc.get_item(iid)
        return view.blockers

    assert asyncio.run(_blockers_for(new_id)) == ()
    # Original still blocked.
    assert blocker_id in asyncio.run(_blockers_for(target_id))
