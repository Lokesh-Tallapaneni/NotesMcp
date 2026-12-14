# ruff: noqa: F811
"""C7: the Tasks toolbar is search plus Filter and Display; each opens one menu of its own."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _desktop(seeded: Seeded, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        bar = page.locator(".filter-bar")
        out["bar_height"] = bar.bounding_box()["height"]
        out["loose_controls"] = [
            name
            for name in ("Assigned to me", "Show done")
            if page.get_by_role("checkbox", name=name).is_visible()
        ] + (["Group by"] if page.get_by_role("group", name="Group by").is_visible() else [])
        filt = page.get_by_role("button", name="Filter", exact=True)
        filt.click()
        menu = page.get_by_role("dialog", name="Filter")
        expect(menu).to_be_visible()
        out["filter_switches"] = [
            menu.get_by_role("switch", name=n).count() for n in ("Assigned to me", "Show done")
        ]
        menu.get_by_role("switch", name="Show done").check()
        expect(page.locator("#open-filter")).to_have_attribute("aria-label", "Filter, 1 on")
        out["count"] = page.locator("#filter-n").inner_text()
        page.keyboard.press("Escape")
        expect(menu).to_be_hidden()
        out["focus_back"] = page.evaluate("document.activeElement.id")
        page.get_by_role("button", name="Display").click()
        display = page.get_by_role("dialog", name="Display")
        out["display_has"] = [
            display.get_by_role("group", name="Group by").count(),
            display.get_by_text("Order").count(),
            display.get_by_role("group", name="Show as").is_visible(),
        ]
        display.get_by_role("button", name="Status").click()
        expect(display.get_by_role("group", name="Show as")).to_be_visible()
        browser.close()
    return out


@pytest.mark.parametrize("width", [1280, 1024])
async def test_desktop_tasks_have_one_filter_and_one_display_menu(
    seeded: Seeded, width: int
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _desktop(seeded, width))
    assert out["bar_height"] < 48, "the toolbar stays on one line"
    assert out["loose_controls"] == []
    assert out["filter_switches"] == [1, 1]
    assert out["count"] == "1" and out["focus_back"] == "open-filter"
    assert out["display_has"] == [1, 1, False]


def _phone(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        out = {"display": page.get_by_role("button", name="Display").is_visible()}
        page.get_by_role("button", name="Filter", exact=True).click()
        out["sheet"] = page.get_by_role("dialog", name="Filter and display").is_visible()
        browser.close()
    return out


async def test_a_phone_keeps_one_filter_button_that_opens_the_sheet(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _phone(seeded))
    assert out == {"display": False, "sheet": True}
