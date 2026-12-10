# ruff: noqa: F811
"""The command palette shows its keyboard hints only where there is a keyboard (review NOTES-23)."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _footer_shown(seeded: Seeded, touch: bool) -> bool:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        size = {"width": 390, "height": 844} if touch else {"width": 1280, "height": 900}
        page = browser.new_context(viewport=size, has_touch=touch, is_mobile=touch).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_load_state("networkidle")
        page.keyboard.press("Control+k")
        expect(page.locator("#palette")).to_be_visible()
        shown = page.locator(".pal-foot").is_visible()
        browser.close()
    return shown


@pytest.mark.parametrize(("touch", "shown"), [(True, False), (False, True)])
async def test_the_palette_footer_shows_keys_only_with_a_keyboard(
    seeded: Seeded, touch: bool, shown: bool
) -> None:
    assert (
        await asyncio.to_thread(_in_browser_thread, lambda: _footer_shown(seeded, touch)) is shown
    )
