# ruff: noqa: F811
"""The phone menu closes on a tap outside it, even where the Menu button sits (NAV-1)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _taps(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 390, "height": 800}, has_touch=True, is_mobile=True
        ).new_page()
        page.goto(f"{seeded.base_url}/today")
        side, menu = page.locator("#side"), page.locator("#tab-menu")
        menu_box = menu.bounding_box()
        assert menu_box is not None
        menu.tap()
        expect(side).to_have_class("side open")
        out["scrim_usable"] = page.evaluate("!document.getElementById('scrim').inert")
        page.mouse.click(375, 400)
        page.wait_for_timeout(100)
        out["after_outside_tap"] = side.get_attribute("class")
        out["focus_back_on_menu"] = page.evaluate("document.activeElement.id")
        menu.tap()
        expect(side).to_have_class("side open")
        page.mouse.click(
            menu_box["x"] + menu_box["width"] / 2, menu_box["y"] + menu_box["height"] / 2
        )
        page.wait_for_timeout(100)
        out["after_menu_spot_tap"] = side.get_attribute("class")
        browser.close()
    return out


async def test_a_tap_outside_the_phone_menu_closes_it(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _taps(seeded))
    assert out["scrim_usable"] is True, out
    assert out["after_outside_tap"] == "side", out
    assert out["focus_back_on_menu"] == "tab-menu", out
    assert out["after_menu_spot_tap"] == "side", out
