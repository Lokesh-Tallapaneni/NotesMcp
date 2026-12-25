"""Sources lists what you have, then what you can connect; one never connected is no problem."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server  # noqa: E402
from tests.e2e.test_settings_sources_fold import three_sources  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        page.goto(f"{server.base_url}/sources")
        offers = page.get_by_role("list", name="Sources you can connect")
        expect(offers).to_be_visible()
        out = {
            "banner": page.locator(".agent-note[role=status]").count(),
            "yours": page.get_by_role("list", name="Your sources").inner_text(),
            "offers": offers.get_by_role("link").all_inner_texts(),
            "to": offers.get_by_role("link", name="Connect Todoist").get_attribute("href"),
            "sync_all": page.locator("#sync-all").is_visible(),
        }
        browser.close()
    return out


async def test_sources_never_connected_are_offered_not_reported(
    three_sources: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(three_sources))
    assert out["banner"] == 0 and out["sync_all"] is False
    assert "Local notes" in out["yours"] and "Todoist" not in out["yours"]
    assert set(out["offers"]) == {"Connect"} and len(out["offers"]) == 3
    assert out["to"] == "/settings/connect?source=todoist"
