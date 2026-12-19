# ruff: noqa: F811
"""E1 in a browser: capture a repeating task, finish it, see the next one (design E01)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        box = page.locator("#capture-input")
        box.fill("Pay rent every month tomorrow")
        # The repeat travels in the create, so the task never exists without it.
        with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/items")
        ):
            box.press("Enter")
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        row = page.locator(".task[data-id]", has_text="Pay rent")
        page.goto(f"{seeded.base_url}/item/{row.get_attribute('data-id')}")
        expect(page.locator("#repeat-sel")).to_have_value("months:1")
        out["title_clean"] = page.locator("h1").first.inner_text()
        page.locator("#repeat-sel").select_option("weeks:2")
        expect(page.locator(".toast.show", has_text="Every other week")).to_be_visible()
        # stop and restart through the select, then finish the task
        page.locator("#repeat-sel").select_option("none")
        expect(page.locator(".toast.show", has_text="Stopped repeating")).to_be_visible()
        page.locator("#repeat-sel").select_option("weeks:1")
        expect(page.locator(".toast.show", has_text="Weekly")).to_be_visible()
        with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/items/bulk")
        ):
            page.get_by_role("button", name="Complete").first.click()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        rows = page.locator(".task[data-id]", has_text="Pay rent")
        out["open_rent"] = rows.count()
        page.goto(f"{seeded.base_url}/item/{rows.first.get_attribute('data-id')}")
        expect(page.locator("#repeat-sel")).to_have_value("weeks:1")
        out["next_repeat"] = page.locator("#repeat-sel").input_value()
        browser.close()
    return out


async def test_s01_capture_repeat_then_complete_makes_the_next_one(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["title_clean"].strip() == "Pay rent"
    assert out["open_rent"] == 1 and out["next_repeat"] == "weeks:1"
