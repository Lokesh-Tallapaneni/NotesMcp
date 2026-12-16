"""Appearance is one place for the theme: Light, Dark or System, each saying where it is kept."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

THEME = "document.documentElement.getAttribute('data-theme')"
SAVED = "localStorage.getItem('nm-theme')"


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 1280, "height": 900}, color_scheme="dark"
        ).new_page()
        _sign_in(page, server, "appearance")
        seg = page.locator("#theme-seg")
        expect(seg).to_be_visible()
        out["choices"] = seg.locator("button").all_inner_texts()
        out["pressed_first"] = seg.locator("[aria-pressed=true]").inner_text()
        out["first_theme"] = page.evaluate(THEME)
        out["sidebar_toggle"] = page.locator("#theme-toggle").count()
        out["theme_note"] = page.locator("#theme-note").inner_text()
        out["palette_note"] = page.locator("#palette-note").inner_text()
        seg.get_by_role("button", name="Light").click()
        out["light"] = [page.evaluate(THEME), page.evaluate(SAVED)]
        page.emulate_media(color_scheme="dark")
        out["light_ignores_computer"] = page.evaluate(THEME)
        seg.get_by_role("button", name="System").click()
        out["system"] = [page.evaluate(THEME), page.evaluate(SAVED)]
        # Following the computer is live: a change there shows without a reload.
        page.emulate_media(color_scheme="light")
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        out["followed"] = True
        page.reload()
        out["pressed_after_reload"] = page.locator("#theme-seg [aria-pressed=true]").inner_text()
        browser.close()
    return out


async def test_the_theme_offers_system_and_says_where_each_choice_is_kept(
    unlocked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out["choices"] == ["Light", "Dark", "System"], out
    assert out["pressed_first"] == "System" and out["first_theme"] == "dark", out
    assert out["sidebar_toggle"] == 0, out
    assert out["theme_note"] == "Kept in this browser only.", out
    assert out["palette_note"].endswith("Saved for every device you sign in from."), out
    assert out["light"] == ["light", "light"] and out["light_ignores_computer"] == "light", out
    assert out["system"] == ["dark", None] and out["followed"] is True, out
    assert out["pressed_after_reload"] == "System", out
