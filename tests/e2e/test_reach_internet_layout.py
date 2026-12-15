"""Access, The internet: the sub-choices are plain rows, so a phone keeps room for the address."""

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


def _flow(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 320, "height": 800}).new_page()
        _sign_in(page, server, "network")
        page.locator("input[name=mode][value=internet]").check()
        url = page.locator("#reach-url")
        expect(url).to_be_visible()
        subs = page.locator("[data-internet] label:has(input[name=via])")
        out = {
            "url_width": url.evaluate("(el) => el.getBoundingClientRect().width"),
            "borders": [
                s.evaluate("(l) => getComputedStyle(l).borderTopWidth") for s in subs.all()
            ],
            "page_fits": page.evaluate(
                "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            ),
        }
        browser.close()
    return out


async def test_internet_choices_do_not_nest_cards(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out["borders"] and all(b == "0px" for b in out["borders"]), out
    assert out["url_width"] >= 240 and out["page_fits"] is True, out
