"""Every Settings panel has a title, and sibling titles are the same level and size."""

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

_HEADINGS = """(pane) => Array.from(pane.querySelectorAll('h2')).map((h) =>
  [h.textContent.trim(), getComputedStyle(h).fontSize, getComputedStyle(h).fontWeight])"""


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "signin")
        for tab, last in (
            ("profile", "Sign-in password"),
            ("network", "Where can NotesMCP be reached from?"),
            ("signin", "Signed-in browsers"),
            ("keys", "Your keys"),
            ("master", "Master key"),
            ("webhooks", "Webhooks"),
        ):
            page.goto(f"{server.base_url}/settings?tab={tab}")
            expect(page.locator("#pane h2", has_text=last)).to_be_visible()
            out[tab] = page.locator("#pane").evaluate(_HEADINGS)
        browser.close()
    return out


async def test_settings_panels_have_matching_titles(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    # Network and Sign-in are two tabs, each asking one question.
    assert [h[0] for h in out["network"]] == ["Where can NotesMCP be reached from?"], out
    assert [h[0] for h in out["signin"]] == ["Who can open NotesMCP?", "Signed-in browsers"], out
    assert [h[0] for h in out["profile"]] == ["Your name", "Sign-in password", "Sign-in codes"]
    sizes = {(h[1], h[2]) for tab in out.values() for h in tab}
    assert len(sizes) == 1, out
