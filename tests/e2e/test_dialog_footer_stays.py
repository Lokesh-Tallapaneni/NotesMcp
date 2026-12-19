"""A dialog taller than the window keeps its buttons on screen while the fields scroll."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked  # noqa: E402,F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

_BUTTON_ON_SCREEN = """b => { const r = b.getBoundingClientRect();
  return r.top >= 0 && r.bottom <= window.innerHeight; }"""


def _flow(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        # A phone held sideways: the key form with its limits open is taller than the window.
        page = browser.new_context(viewport={"width": 740, "height": 360}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=keys")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="New key").click()
        form = page.locator("#mint-form")
        form.wait_for()
        form.get_by_text("Limit to some projects or actions").click()
        form.locator("input[name=kind][value=agent]").check()
        box = form.locator("xpath=ancestor-or-self::*[contains(@class,'dialog-box')][1]")
        out["taller"] = box.evaluate("b => b.scrollHeight > b.clientHeight")
        box.evaluate("b => { b.scrollTop = 0; }")
        create = page.get_by_role("button", name="Create key")
        out["on_screen"] = create.evaluate(_BUTTON_ON_SCREEN)
        browser.close()
    return out


async def test_a_tall_dialog_keeps_its_buttons_on_screen(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(locked))
    assert out == {"taller": True, "on_screen": True}
