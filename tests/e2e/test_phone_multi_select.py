# ruff: noqa: F811
"""Phone-width Tasks: a long-press selects a row, taps add more, the bulk bar acts (A-B18)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
PHONE = {"width": 390, "height": 844}


def _long_press(page: Any, row: Any) -> None:
    box = row.bounding_box()
    at = {"pointerType": "touch", "isPrimary": True, "bubbles": True}
    at |= {"clientX": box["x"] + box["width"] / 2, "clientY": box["y"] + box["height"] / 2}
    row.locator(".t-title").dispatch_event("pointerdown", at)
    page.wait_for_timeout(700)
    row.locator(".t-title").dispatch_event("pointerup", at)
    row.locator(".t-title").dispatch_event("contextmenu", {"bubbles": True, "cancelable": True})
    row.locator(".t-title").dispatch_event("click", {"bubbles": True})


def _select(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        first = page.locator(".task[data-id]", has_text="Phone pick 1")
        second = page.locator(".task[data-id]", has_text="Phone pick 2")
        expect(first).to_be_visible()
        _long_press(page, first)
        expect(page.locator("#bulk")).to_be_visible()
        out["after_press"] = page.locator("#bulk-n").inner_text()
        out["menu"] = page.locator("#row-menu").count()
        out["box_shown"] = first.locator("input[type=checkbox]").is_visible()
        page.wait_for_timeout(400)  # a person's next tap, not the click the lift itself makes
        second.locator(".t-title").tap()
        expect(page.locator("#bulk-n")).to_have_text("2 selected")
        bar = page.locator("#bulk").bounding_box()
        out["bar_on_screen"] = bool(bar) and bar["y"] + bar["height"] <= PHONE["height"]
        page.locator("#bulk [data-bulk=done]").click()
        expect(page.locator(".toast.show", has_text="Completed 2 tasks")).to_be_visible()
        out["bar_after"] = page.locator("#bulk").is_hidden()
        browser.close()
    return out


async def test_a_long_press_starts_selection_on_a_phone(seeded: Seeded) -> None:
    for n in (1, 2):
        await seeded.svc.add_item(title=f"Phone pick {n}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _select(seeded))
    assert out["after_press"] == "1 selected" and out["menu"] == 0 and out["box_shown"], out
    assert out["bar_on_screen"] and out["bar_after"], out
