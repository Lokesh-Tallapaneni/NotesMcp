# ruff: noqa: F811
"""The one date picker keeps focus on a month step and walks days with the arrows (WEB-006)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._item_props import show_property  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

FOCUSED = (
    "() => [document.activeElement.getAttribute('aria-label'),"
    " document.activeElement.dataset.day || '']"
)


def _keys(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        show_property(page, "Due date")
        dialog = page.get_by_role("dialog", name="Due date")
        dialog.get_by_role("textbox", name="Type a date").fill("next thu")
        dialog.get_by_role("button", name="Next month").click()
        out["after_step"] = page.evaluate(FOCUSED)[0]
        out["typed_kept"] = dialog.get_by_role("textbox", name="Type a date").input_value()
        page.keyboard.press("Enter")  # Enter on the focused step button steps again
        out["still_open"] = dialog.count()
        first = dialog.locator(".dp-day:not(.out)").first
        out["label"] = first.get_attribute("aria-label")
        first.focus()
        page.keyboard.press("ArrowRight")
        out["right"] = page.evaluate(FOCUSED)[1]
        out["first"] = first.get_attribute("data-day")
        page.keyboard.press("ArrowUp")
        out["up_crosses"] = page.evaluate(FOCUSED)[1]
        out["heading"] = dialog.locator(".dp-head b").inner_text()
        browser.close()
    return out


async def test_the_picker_keeps_focus_and_walks_days_with_the_arrows(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Pick me a day", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _keys(seeded, str(item.id)))
    # A month step redrew the whole picker and dropped focus (with Esc and the arrows) to the page.
    assert out["after_step"] == "Next month" and out["typed_kept"] == "next thu", out
    assert out["still_open"] == 1, out
    # A day says its weekday and year, not only "19 December".
    weekday, _day, _month, year = out["label"].split(" ")
    assert weekday.endswith("day") and len(year) == 4, out
    year_, month, day = (int(x) for x in out["first"].split("-"))
    assert out["right"] == f"{year_:04d}-{month:02d}-{day + 1:02d}", out
    # Up from the 2nd goes a week back, into the month before, which the picker then shows.
    assert out["up_crosses"] < out["first"] and out["heading"] != "", out
