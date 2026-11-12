"""Settings sections are a left nav on wide screens and stay usable on narrow ones."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked  # noqa: E402,F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _layout(server: Server) -> dict[str, dict[str, bool]]:
    out: dict[str, dict[str, bool]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for name, width in (("wide", 1280), ("narrow", 600)):
            page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
            page.goto(f"{server.base_url}/settings/login?next=/settings")
            page.fill("input[name=passphrase]", PASSPHRASE)
            page.keyboard.press("Enter")
            tabs = page.locator("#tabs .tab")
            tabs.first.wait_for()
            first, second = tabs.nth(0).bounding_box(), tabs.nth(1).bounding_box()
            pane = page.locator("#pane").bounding_box()
            assert first and second and pane
            out[name] = {
                "stacked": second["y"] > first["y"] + first["height"] - 2
                and abs(second["x"] - first["x"]) < 2,
                "pane_right": pane["x"] > first["x"] + first["width"] - 2,
                "no_overflow": bool(
                    page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                ),
            }
        browser.close()
    return out


async def test_settings_nav_is_vertical_when_wide_and_horizontal_when_narrow(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _layout(locked))
    assert out["wide"] == {"stacked": True, "pane_right": True, "no_overflow": True}
    assert out["narrow"]["stacked"] is False and out["narrow"]["pane_right"] is False
    assert out["narrow"]["no_overflow"] is True
