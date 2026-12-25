# ruff: noqa: F811
"""Snooze Undo in a real browser: Today, Tasks (bulk) and the item page restore the item.

Scenario ids (S01...) match claudedocs/design/A03-snooze-undo.md.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import pick  # noqa: E402
from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e


def _view(page: Any, item_id: str) -> dict[str, Any]:
    return page.evaluate(
        "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json()).item", item_id
    )


def _record_snooze_edit(request: Any, calls: list[str]) -> None:
    """Note each bulk snooze or wake as ``/items/{id}/snooze`` or ``/items/{id}/unsnooze``."""
    body = request.post_data_json if request.url.endswith("/api/v1/items/bulk") else None
    if isinstance(body, dict) and body.get("action") in ("snooze", "wake"):
        verb = "unsnooze" if body["action"] == "wake" else "snooze"
        calls.extend(f"/items/{item_id}/{verb}" for item_id in body["ids"])


def _choose_tomorrow(page: Any) -> None:
    page.locator("#snooze-menu button.menu-item[data-key]:not([data-key=pick])").nth(1).click()


def _today(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        calls: list[str] = []
        page.on(
            "request",
            lambda r: _record_snooze_edit(r, calls),
        )
        page.goto(f"{seeded.base_url}/today")
        row = page.locator(".row", has_text="Overdue S01").first
        row.get_by_role("button", name="Actions for Overdue S01").click()
        page.get_by_role("menuitem", name="Snooze…").click()
        out["menu"] = page.locator("#snooze-menu").get_attribute("aria-label")
        _choose_tomorrow(page)
        page.wait_for_selector(".toast.show")
        out["snoozed"] = _view(page, item_id)["snoozed_until"] is not None
        expect(page.locator("#act .row", has_text="Overdue S01")).to_have_count(0)
        page.locator(".toast .btn").click()
        expect(page.locator("#act .row", has_text="Overdue S01")).to_have_count(1)
        out["after_undo"] = _view(page, item_id)["snoozed_until"]
        out["calls"] = list(calls)
        browser.close()
    return out


async def test_s01_today_undo_brings_the_task_back_at_once(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(
        title="Overdue S01", is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today(seeded, str(item.id)))
    assert out["snoozed"] is True and out["after_undo"] is None
    assert out["menu"] == "Snooze until"
    assert out["calls"] == [f"/items/{item.id}/snooze", f"/items/{item.id}/unsnooze"], out["calls"]


def _tasks(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        ids = [r.get_attribute("data-id") for r in page.locator(".task[data-id]").all()]
        for row in page.locator(".task[data-id]").all()[:2]:
            pick(row)
        page.locator("[data-bulk=snooze]").click()
        _choose_tomorrow(page)
        page.wait_for_selector(".toast.show")
        out["snoozed"] = sorted(i for i in ids if _view(page, i)["snoozed_until"])
        page.locator(".toast .btn").click()
        page.wait_for_timeout(800)
        out["awake"] = [i for i in ids if _view(page, i)["snoozed_until"] is None]
        out["rows"] = page.locator(".task[data-id]").count()
        browser.close()
    return out


async def test_s02_s03_tasks_bulk_snooze_undo_restores_exactly_what_changed(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks(seeded))
    assert len(out["snoozed"]) == 2
    assert len(out["awake"]) == 3 and out["rows"] == 3


def _item_page(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("[data-do=snooze]").click()
        page.locator("#snooze-menu button.menu-item[data-key]:not([data-key=pick])").last.click()
        page.wait_for_selector(".toast.show")
        out["changed"] = _view(page, item_id)["snoozed_until"]
        page.locator(".toast .btn").click()
        page.wait_for_timeout(800)
        out["restored"] = _view(page, item_id)["snoozed_until"]
        browser.close()
    return out


async def test_s05_item_page_undo_restores_the_earlier_snooze(seeded: Seeded) -> None:
    earlier = datetime.now(UTC) + timedelta(days=10)
    item = await seeded.svc.add_item(title="Item S05", is_task=True)
    await seeded.svc.snooze(item.id, earlier)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _item_page(seeded, str(item.id)))
    assert out["changed"] is not None and out["changed"] != out["restored"]
    assert abs(datetime.fromisoformat(out["restored"]) - earlier) < timedelta(seconds=1)
