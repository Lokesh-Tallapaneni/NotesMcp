"""Connect lists sources plainly: each row is the target, and no row has a primary button."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, _sign_in  # noqa: E402
from tests.e2e.test_settings_sources_fold import three_sources  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        expect(page.locator("[data-pick]")).to_have_count(3)
        out: dict[str, Any] = {
            "primary": page.locator("[data-pick].primary").count(),
            "cursor": page.locator(".connect-row").first.evaluate(
                "(r) => getComputedStyle(r).cursor"
            ),
        }
        page.locator(".connect-row", has_text="Notion").locator(".title").click()
        heading = page.get_by_role("heading", name="Sign in to Notion")
        heading.wait_for(timeout=5000)
        out["heading"] = heading.is_visible()
        browser.close()
    return out


async def test_connect_rows_are_the_target(three_sources: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(three_sources))
    assert out == {"primary": 0, "cursor": "pointer", "heading": True}
