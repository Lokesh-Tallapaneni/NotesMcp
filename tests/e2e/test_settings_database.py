"""Settings, Data tab, names the database in use as information, with how to change it."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.databases import TEST_DATABASE  # noqa: E402
from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        _sign_in(page, server, "data")
        note = page.locator("#db-note")
        expect(note).to_be_visible()
        panel = page.locator("#server-config")
        out = {
            "text": note.inner_text(),
            "how": panel.locator("details").evaluate("(d) => d.textContent"),
            "controls": panel.locator("input, select, button, a").count(),
            "overflow": page.evaluate(
                "() => document.documentElement.scrollWidth > window.innerWidth"
            ),
        }
        browser.close()
    return out


@pytest.mark.parametrize("width", [1280, 390], ids=["desktop", "phone"])
async def test_the_data_tab_names_the_database_without_a_control(
    unlocked: Server,  # noqa: F811
    width: int,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked, width))
    assert out["text"].startswith(f"{TEST_DATABASE} ("), out
    assert "NOTESMCP_DATABASE_URL" in out["how"] and "then restart" in out["how"]
    assert out["controls"] == 0, "a read-only setting must not look like a control"
    assert not out["overflow"], "a long database path must not widen the page"
