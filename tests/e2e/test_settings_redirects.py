# ruff: noqa: E501, F811
"""The old Access control, API keys and Master key pages open the right Settings tab (design B11)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

OLD = {
    "/settings/security": ("signin", "Allowed"),
    "/settings/security/api-keys": ("keys", "Mint"),
    "/settings/security/master-key": ("master", "master key"),
}


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for old, (tab, _text) in OLD.items():
            # signed out: the sign-in page comes first and sends you on to the right tab
            page.context.clear_cookies()
            page.goto(f"{server.base_url}{old}")
            page.wait_for_url("**/settings/login**")
            page.fill("input[name=passphrase]", PASSPHRASE)
            page.keyboard.press("Enter")
            page.wait_for_url(f"**/settings?tab={tab}")
            selected = page.locator(f'#tabs [data-tab="{tab}"]')
            expect(selected).to_have_attribute("aria-selected", "true")
            out[tab] = (
                page.locator("#pane").inner_text()[:200] if page.locator("#pane").count() else ""
            )
        browser.close()
    return out


async def test_old_settings_pages_land_on_their_tab(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert set(out) == {"signin", "keys", "master"}
