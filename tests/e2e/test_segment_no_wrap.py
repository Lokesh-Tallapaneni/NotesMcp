"""A segmented control's labels stay on one line on a phone; the row around it wraps instead."""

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

_LINES = """(b) => {
  const r = document.createRange();
  r.selectNodeContents(b);
  return r.getClientRects().length;
}"""


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for width in (320, 390):
            page = browser.new_context(viewport={"width": width, "height": 800}).new_page()
            _sign_in(page, server, "mcp")
            # The raw config, and its Transport switch, sit in the closed Advanced section.
            page.locator("#mcp-advanced > summary").click()
            seg = page.locator(".seg[aria-label=Transport]")
            expect(seg).to_be_visible()
            out[width] = {
                "lines": [b.evaluate(_LINES) for b in seg.locator("button").all()],
                "inside": seg.evaluate(
                    "(s) => s.getBoundingClientRect().right <= document.documentElement.clientWidth"
                ),
            }
            page.context.close()
        browser.close()
    return out


async def test_the_transport_switch_stays_on_one_line(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    for width, got in out.items():
        assert got == {"lines": [1, 1], "inside": True}, (width, got)
