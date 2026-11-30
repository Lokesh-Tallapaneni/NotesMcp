# ruff: noqa: F811
"""The web Map graph zooms and pans like the phone's: buttons, Ctrl+wheel, keys and dragging."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

SVG = "#map-panel svg[aria-label='Dependency map']"


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 700, "height": 700}).new_page()
        page.goto(f"{seeded.base_url}/map")
        page.wait_for_selector(SVG)

        def width() -> float:
            return float(page.locator(SVG).get_attribute("width") or 0)

        base = width()
        out["starts_at_100"] = page.locator("#zoom-pct").inner_text() == "100%"
        page.get_by_role("button", name="Zoom in").click()
        out["zoom_in_grows"] = width() > base and page.locator("#zoom-pct").inner_text() == "125%"
        page.get_by_role("button", name="Zoom out").click()
        page.get_by_role("button", name="Zoom out").click()
        out["zoom_out_shrinks"] = width() < base
        page.get_by_role("button", name="Reset").click()
        out["reset"] = width() == base and page.locator("#zoom-pct").inner_text() == "100%"
        page.locator("#map-panel").focus()
        page.keyboard.press("+")
        out["key_plus"] = width() > base
        page.keyboard.press("0")
        out["key_zero"] = width() == base
        for _ in range(12):
            page.get_by_role("button", name="Zoom in").click()
        out["capped"] = page.locator("#zoom-pct").inner_text() == "250%"

        panel = page.locator("#map-panel")
        before = panel.evaluate("e => e.scrollLeft")
        box = panel.bounding_box()
        assert box is not None
        page.mouse.move(box["x"] + 300, box["y"] + 200)
        page.mouse.down()
        page.mouse.move(box["x"] + 100, box["y"] + 120, steps=6)
        page.mouse.up()
        out["drag_pans"] = panel.evaluate("e => e.scrollLeft") > before
        out["drag_is_not_a_click"] = page.url.endswith("/map")
        browser.close()
    return out


async def test_the_web_map_zooms_and_pans(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert all(out.values()), out
