# ruff: noqa: F811
"""C14: below 1200 px a tapped task opens as a sheet over the list; its title links to its page."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _tap(seeded: Seeded, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(
            viewport={"width": width, "height": 800}, reduced_motion="reduce"
        )
        page = context.new_page()
        page.goto(f"{seeded.base_url}/tasks")
        row = page.locator(".task[data-id]", has_text=f"Peek me {width}")
        expect(row).to_be_visible()
        item_id = row.get_attribute("data-id")
        out["title_href"] = row.locator("a.t-title").get_attribute("href")
        box = row.bounding_box()
        assert box
        row.click(position={"x": box["width"] * 0.7, "y": box["height"] / 2})
        sheet = page.locator("#peek-sheet")
        out["sheet_open"] = sheet.is_visible()
        if out["sheet_open"]:
            box = sheet.bounding_box()
            assert box
            out["sheet_at_bottom"] = abs(box["y"] + box["height"] - 800) < 2
            out["sheet_has_open"] = sheet.get_by_role("link", name="Open", exact=True).is_visible()
            sheet.get_by_role("button", name="Snooze").click()
            snooze = page.locator("#snooze-menu")
            out["snooze_shown"] = snooze.is_visible()
            snooze.get_by_role("menuitem").first.click()
            expect(sheet).to_be_hidden()
            expect(page.locator(".toast", has_text=f"Peek me {width}")).to_contain_text("Snoozed")
        else:
            out["aside_visible"] = page.locator("#peek").is_visible()
            page.locator(".task[data-id]", has_text=f"Open me {width}").locator("a.t-title").click()
            out["wide_title_click_stays"] = page.url.endswith("/tasks")
        page.goto(f"{seeded.base_url}/tasks")
        link = page.locator(".task[data-id]", has_text=f"Open me {width}").locator("a.t-title")
        if width < 1200:
            link.click()
            page.wait_for_url("**/item/**")
            out["title_opens_page"] = True
        out["id"] = item_id
        browser.close()
    return out


async def test_a_tap_on_a_narrow_screen_opens_the_task_as_a_sheet(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Peek me 900", is_task=True)
    await seeded.svc.add_item(title="Open me 900", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tap(seeded, 900))
    assert out["title_href"] == f"/item/{out['id']}"
    assert out["sheet_open"] and out["sheet_at_bottom"] and out["sheet_has_open"]
    assert out["snooze_shown"] is True
    assert out["title_opens_page"] is True


async def test_a_wide_screen_keeps_the_side_peek(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Peek me 1280", is_task=True)
    await seeded.svc.add_item(title="Open me 1280", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tap(seeded, 1280))
    assert out["sheet_open"] is False
    assert out["aside_visible"] is True
    assert out["wide_title_click_stays"] is True
