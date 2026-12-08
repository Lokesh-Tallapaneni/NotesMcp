# ruff: noqa: F811
"""Phone-width Tasks: a long-press selects a row, taps add more, the bulk bar acts (A-B18)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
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
    expect(page.locator("#bulk")).to_be_visible()  # selected while the finger is still down
    row.locator(".t-title").dispatch_event("pointerup", at)
    row.locator(".t-title").dispatch_event("contextmenu", at | {"cancelable": True})
    row.locator(".t-title").dispatch_event("click", at)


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
        second.locator(".t-title").tap()
        expect(page.locator("#bulk-n")).to_have_text("2 selected")
        bar = page.locator("#bulk").bounding_box()
        out["bar_on_screen"] = bool(bar) and bar["y"] + bar["height"] <= PHONE["height"]
        page.locator("#bulk [data-bulk=done]").click()
        expect(page.locator(".toast.show", has_text="Completed 2 tasks")).to_be_visible()
        # The bar leaves with its exit motion, so wait for it rather than look once.
        expect(page.locator("#bulk")).to_be_hidden()
        out["bar_after"] = True
        browser.close()
    return out


async def test_a_long_press_starts_selection_on_a_phone(seeded: Seeded) -> None:
    for n in (1, 2):
        await seeded.svc.add_item(title=f"Phone pick {n}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _select(seeded))
    assert out["after_press"] == "1 selected" and out["menu"] == 0 and out["box_shown"], out
    assert out["bar_on_screen"] and out["bar_after"], out


def _chrome_long_press(seeded: Seeded) -> dict[str, Any]:
    """Chrome on Android sends contextmenu at its own long-press time, while the finger is down."""
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        row = page.locator(".task[data-id]", has_text="Held early")
        expect(row).to_be_visible()
        box = row.bounding_box()
        at = {"pointerType": "touch", "isPrimary": True, "bubbles": True}
        at |= {"clientX": box["x"] + box["width"] / 2, "clientY": box["y"] + box["height"] / 2}
        title = row.locator(".t-title")
        title.dispatch_event("pointerdown", at)
        title.dispatch_event("contextmenu", at | {"cancelable": True})
        menu = page.locator("#row-menu")
        out = {"menu": menu.count(), "bulk": page.locator("#bulk").is_visible()}
        page.wait_for_timeout(700)  # past the page's own long-press time: nothing more may happen
        title.dispatch_event("pointerup", at)
        title.dispatch_event("click", at)
        out |= {"menu_after": menu.count(), "n": page.locator("#bulk-n").inner_text()}
        browser.close()
    return out


async def test_chromes_early_long_press_menu_selects_the_row_instead(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Held early", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _chrome_long_press(seeded))
    assert out == {"menu": 0, "bulk": True, "menu_after": 0, "n": "1 selected"}, out


def _middle(box: dict[str, float]) -> float:
    return box["y"] + box["height"] / 2


def _selecting_layout(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        row = page.locator(".task[data-id]", has_text="Laid out")
        expect(row).to_be_visible()
        hints = page.locator(".hints").is_visible()
        _long_press(page, row)
        box, title = row.bounding_box(), row.locator(".t-title").bounding_box()
        mark = row.locator("svg.st").bounding_box()
        due = row.locator(".t-due").bounding_box()
        box_input = row.locator("input[type=checkbox]")
        tick = box_input.evaluate("c => getComputedStyle(c, '::after').display")
        browser.close()
    return {
        "hints": hints,
        "title_after_mark": 0 <= title["x"] - (mark["x"] + mark["width"]) <= 16,
        "due_on_the_title_line": abs(_middle(due) - _middle(title)) < 8,
        "one_line_row": box["height"] < 60,
        "tick_drawn": tick != "inline",
    }


async def test_selecting_on_a_phone_keeps_each_row_on_one_line(seeded: Seeded) -> None:
    # A date, so the due column is drawn and has to share the line.
    due = datetime.now(UTC) + timedelta(days=2)
    await seeded.svc.add_item(title="Laid out", is_task=True, due_at=due)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _selecting_layout(seeded))
    assert out == {
        "hints": False,
        "title_after_mark": True,
        "due_on_the_title_line": True,
        "one_line_row": True,
        "tick_drawn": True,
    }, out
