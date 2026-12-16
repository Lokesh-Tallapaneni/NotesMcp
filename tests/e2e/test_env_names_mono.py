"""Every setting name (NOTESMCP_...) shown in Settings is drawn in the mono family."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, locked, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

# Each text node naming a setting, with the font of the element that holds it.
_PLAIN = """(root) => {
  const out = [], walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (!/NOTESMCP_[A-Z_]+/.test(n.nodeValue)) continue;
    const font = getComputedStyle(n.parentElement).fontFamily;
    if (!/mono/i.test(font)) out.push(n.nodeValue.trim());
  }
  return out;
}"""


def _plain_names(
    server: Server, tabs: tuple[str, ...], pages: tuple[str, ...]
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, tabs[0])
        for tab in tabs:
            page.goto(f"{server.base_url}/settings?tab={tab}")
            expect(page.locator("#pane .skeleton")).to_have_count(0)
            expect(page.locator("#pane")).to_contain_text("NOTESMCP_")
            out[tab] = page.locator("#pane").evaluate(_PLAIN)
        if pages:
            # Agents shows its tiles once a key exists.
            page.goto(f"{server.base_url}/settings?tab=keys")
            page.get_by_role("button", name="New key").click()
            page.fill("#mint-form input[name=label]", "claude")
            page.get_by_role("button", name="Create key").click()
            expect(page.get_by_label("New API key")).to_be_visible()
        for path in pages:
            page.goto(f"{server.base_url}{path}")
            expect(page.locator("main")).to_contain_text("NOTESMCP_")
            out[path] = page.locator("main").evaluate(_PLAIN)
        browser.close()
    return out


async def test_setting_names_are_mono(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(
        _in_browser_thread,
        lambda: _plain_names(unlocked, ("mcp", "data"), ()),
    )
    assert all(v == [] for v in out.values()), out


async def test_the_locked_note_names_the_master_key_setting_in_mono(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _plain_names(locked, ("sources",), ())
    )
    assert out == {"sources": []}, out
