# ruff: noqa: F811
"""Fields are 16 px on touch so iOS never zooms; a focused field has a solid ring (TYP-1, BTN-3)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

SIZE = "el => parseFloat(getComputedStyle(el).fontSize)"


def _sizes(seeded: Seeded, touch: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        size = {"width": 390, "height": 844} if touch else {"width": 1280, "height": 900}
        page = browser.new_context(viewport=size, has_touch=touch, is_mobile=touch).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#filter").wait_for()
        out["coarse"] = page.evaluate("matchMedia('(pointer: coarse)').matches")
        out["filter"] = page.locator("#filter").evaluate(SIZE)
        out["notes"] = page.locator("dialog:has(#ni-h) textarea[name=body]").evaluate(SIZE)
        page.keyboard.press("Control+k")
        expect(page.locator("#palette")).to_be_visible()
        out["palette"] = page.locator("#palette-input").evaluate(SIZE)
        out["palette_ring"] = page.locator("#palette-input").evaluate(
            "el => getComputedStyle(el).outlineStyle"
        )
        browser.close()
    return out


def _ring(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        field = page.locator("#filter")
        field.focus()
        ring: dict[str, Any] = field.evaluate(
            """el => { const s = getComputedStyle(el);
              return { style: s.outlineStyle, width: s.outlineWidth }; }"""
        )
        browser.close()
    return ring


async def test_fields_are_16px_on_touch_and_stay_small_with_a_mouse(seeded: Seeded) -> None:
    touch = await asyncio.to_thread(_in_browser_thread, lambda: _sizes(seeded, True))
    assert touch["coarse"] is True, touch
    assert touch["filter"] >= 16 and touch["notes"] >= 16 and touch["palette"] >= 16, touch
    mouse = await asyncio.to_thread(_in_browser_thread, lambda: _sizes(seeded, False))
    assert mouse["coarse"] is False and mouse["filter"] < 16, mouse
    # The palette's input is the focused search bar while it is open; it draws no ring.
    assert mouse["palette_ring"] == "none", mouse


async def test_a_focused_field_draws_a_solid_accent_ring(seeded: Seeded) -> None:
    ring = await asyncio.to_thread(_in_browser_thread, lambda: _ring(seeded))
    assert ring["style"] == "solid" and ring["width"] == "2px", ring
