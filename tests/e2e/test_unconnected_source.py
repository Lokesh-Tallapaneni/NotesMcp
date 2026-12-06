"""An item from a source that is not connected: actions say why they are off, nothing fails raw.

Scenario ids match claudedocs/design/A05-disconnected-source.md.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import LiveServer, _in_browser_thread, _launch  # noqa: E402
from tests.web.test_unconnected_source import _aggregator_with_unconnected_github  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
async def server() -> AsyncIterator[str]:
    svc, _ = await _aggregator_with_unconnected_github()
    async with LiveServer(create_app(service=svc)) as live:
        yield f"http://{live.authority}"


def _flow(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/item/gh1")
        complete = page.get_by_role("button", name="Complete")
        expect(complete).to_be_disabled()  # S01
        out["why"] = complete.get_attribute("title")
        # Snoozing is kept on this server for local items only, so a provider item has no Snooze.
        out["snooze_shown"] = page.get_by_role("button", name="Snooze").count()
        expect(page.locator("#cm-list")).to_contain_text("Connect GitHub")  # S02
        out["comments"] = page.locator("#cm-list").inner_text()
        out["form_hidden"] = page.locator("#cm-form").is_hidden()
        out["no_raw"] = "does not support" not in page.content()
        browser.close()
    return out


async def test_s01_s02_actions_are_off_with_a_reason_and_comments_say_connect(server: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(server))
    assert out["why"] == "Connect GitHub to change this."
    assert out["snooze_shown"] == 0 and out["form_hidden"] is True and out["no_raw"] is True
    assert "Connect GitHub" in out["comments"] and "credentials" not in out["comments"]
