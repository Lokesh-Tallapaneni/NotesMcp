# ruff: noqa: F811
"""A Tasks sheet that a wider window hides is closed, so the page is not left inert behind it."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
OPEN = "() => [...document.querySelectorAll('dialog[open]')].map(d => d.id)"
FOCUS = "() => document.activeElement && document.activeElement.id"


def _widen(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 590, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#open-filter").click()
        expect(page.locator("#sheet")).to_be_visible()
        page.set_viewport_size({"width": 700, "height": 800})
        page.wait_for_timeout(300)
        out["filter_open"] = page.evaluate(OPEN)
        out["filter_focus"] = page.evaluate(FOCUS)
        page.close()
        page = browser.new_context(viewport={"width": 1100, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        row = page.locator("#list .task").first
        row.focus()
        page.keyboard.press(" ")
        expect(page.locator("#peek-sheet")).to_be_visible()
        page.set_viewport_size({"width": 1280, "height": 800})
        page.wait_for_timeout(300)
        out["peek_open"] = page.evaluate(OPEN)
        out["side_peek"] = "no-peek" not in (
            page.locator("#task-cols").get_attribute("class") or ""
        )
        browser.close()
    return out


async def test_widening_the_window_closes_the_sheets_it_hides(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _widen(seeded))
    assert out["filter_open"] == [] and out["filter_focus"] == "open-filter", out
    # The peek moves to the side panel, and task shortcuts work again (no dialog left open).
    assert out["peek_open"] == [] and out["side_peek"], out
