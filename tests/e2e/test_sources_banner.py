"""The Sources page names each reason once and does not count items from a sync that never ran."""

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
        banner = page.locator(".agent-note[role=status]")
        expect(banner).to_be_visible()
        out = {
            "banner": banner.inner_text(),
            "notes": [page.locator(f"#note-{n}").inner_text() for n in ("todoist", "github")],
        }
        browser.close()
    return out


async def test_the_sources_banner_groups_its_reasons(three_sources: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(three_sources))
    assert out["banner"].count("never set up") == 1, out["banner"]
    assert "3 sources need you" in out["banner"]
    assert all("from last sync" not in n and "Not synced yet" in n for n in out["notes"]), out
