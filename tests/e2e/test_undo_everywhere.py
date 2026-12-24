# ruff: noqa: E501, F811
"""Undo for drag-to-date and priority changes, and for Inbox Complete / Archive Restore (design B07, B09)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._item_props import show_property  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _drag_then_undo(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{seeded.base_url}/api/v1/items",
            data={"title": "Mover B7", "is_task": True},
            headers=HDR,
        ).json()["id"]
        today = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
        page.request.patch(
            f"{seeded.base_url}/api/v1/items/{made}", data={"due": today.isoformat()}, headers=HDR
        )
        out["original"] = page.request.get(
            f"{seeded.base_url}/api/v1/items/{made}", headers=HDR
        ).json()["item"]["due_at"]
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        chip = page.locator(f'.cal-chip[data-id="{made}"]')
        chip.wait_for()
        tomorrow = today + timedelta(days=1)
        chip.drag_to(
            page.locator(f'.cal-cell[data-day="{tomorrow.year}-{tomorrow.month}-{tomorrow.day}"]')
        )
        toast = page.locator(".toast.show", has_text="Moved to")
        expect(toast).to_be_visible()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator(".toast", has_text="Moved to")).to_have_count(0)
        page.wait_for_timeout(500)
        out["after_undo"] = page.request.get(
            f"{seeded.base_url}/api/v1/items/{made}", headers=HDR
        ).json()["item"]["due_at"]
        browser.close()
    return out


async def test_dragging_to_another_day_can_be_undone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _drag_then_undo(seeded))
    assert datetime.fromisoformat(out["after_undo"]) == datetime.fromisoformat(out["original"])


def _priority_undo(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        show_property(page, "Priority").select_option("high")
        toast = page.locator(".toast.show", has_text="Priority high: Prio B7")
        expect(toast).to_be_visible()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator(".toast.show", has_text="Priority cleared: Prio B7")).to_be_visible()
        out["select"] = page.locator("#prio-sel").input_value()
        out["server"] = page.request.get(
            f"{seeded.base_url}/api/ui/items/{item_id}/view", headers=HDR
        ).json()["priority"]
        browser.close()
    return out


async def test_changing_priority_can_be_undone(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Prio B7", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _priority_undo(seeded, str(item.id)))
    assert out["select"] == "none" and out["server"] in (None, "none")


def _inbox_complete_undo(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/inbox")
        row = page.locator("#list .row", has_text="Inbox B9").first
        expect(row).to_be_visible()
        row.locator("[data-done]").click()
        toast = page.locator(".toast.show", has_text="Completed")
        expect(toast).to_be_visible()
        toast.get_by_role("button", name="Undo").click()
        page.wait_for_timeout(600)
        out["done"] = page.request.get(
            f"{seeded.base_url}/api/ui/items/{item_id}/view", headers=HDR
        ).json()["item"]["done"]
        browser.close()
    return out


async def test_inbox_complete_can_be_undone(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Inbox B9", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _inbox_complete_undo(seeded, str(item.id))
    )
    assert out["done"] is False
