# ruff: noqa: F811
"""A toast never hides the last row: the page gets room under its content while toasts show."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _toast(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 700}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["room_before"] = page.evaluate(
            "getComputedStyle(document.documentElement).getPropertyValue('--toast-clearance').trim()"
        )
        page.evaluate("NM.toast('Added to Inbox: Row', function () {})")
        page.locator(".toast.show").wait_for()
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(300)
        last = page.locator(".task[data-id]").last.bounding_box()
        toast = page.locator(".toast.show").bounding_box()
        out["clear_of_toast"] = (
            last is not None and toast is not None and last["y"] + last["height"] <= toast["y"] + 1
        )
        fab = page.locator(".fab").bounding_box()
        out["clear_of_plus"] = (
            fab is not None
            and toast is not None
            and (
                toast["x"] + toast["width"] <= fab["x"] or toast["y"] + toast["height"] <= fab["y"]
            )
        )
        page.locator(".toast .toast-x").click()
        expect(page.locator(".toast")).to_have_count(0)
        out["room_after"] = page.evaluate(
            "getComputedStyle(document.documentElement).getPropertyValue('--toast-clearance').trim()"
        )
        browser.close()
    return out


async def test_the_last_row_scrolls_clear_of_a_toast_and_the_room_goes_with_it(
    seeded: Seeded,
) -> None:
    for i in range(14):
        await seeded.svc.add_item(title=f"Row {i}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _toast(seeded))
    assert out["room_before"] in ("", "0px")
    assert out["clear_of_toast"] is True and out["clear_of_plus"] is True
    assert out["room_after"] == "0px"
