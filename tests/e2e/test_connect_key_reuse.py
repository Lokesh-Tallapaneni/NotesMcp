# ruff: noqa: F811
"""C17: pressing a tool's button again keeps its key; Replace asks first and hands over on the
new key's first use; dead keys wait."""

from __future__ import annotations

import asyncio
import urllib.request
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _use(base_url: str, text: str) -> int:
    token = text.split("Bearer ")[1].split('"')[0].strip()
    req = urllib.request.Request(
        f"{base_url}/api/ui/nav/counts", headers={"Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(req) as answer:
        return int(answer.status)


def _press(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dmcp")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=mcp")
        page.get_by_role("button", name="Another computer").click()
        tools = page.get_by_role("group", name="AI tool")
        tools.get_by_role("button", name="Claude Code").click()
        page.get_by_role("button", name="Make a key for Claude Code").click()
        first = page.locator("[data-ai-text]").inner_text()
        out["used"] = _use(server.base_url, first)
        tools.get_by_role("button", name="Claude Code").click()
        page.get_by_role("button", name="Make a key for Claude Code").click()
        kept = page.locator("[data-ai-out] .kept-key")
        expect(kept).to_contain_text("already has a key in use")
        out["text_after_second_press"] = page.locator("[data-ai-text]").count()
        kept.get_by_role("button", name="Replace the key…").click()
        expect(kept).to_contain_text("old key keeps working until Claude Code connects")
        kept.get_by_role("button", name="Cancel").click()
        out["cancelled_kept"] = page.locator("[data-ai-text]").count() == 0
        kept.get_by_role("button", name="Replace the key…").click()
        kept.get_by_role("button", name="Replace key").click()
        expect(page.locator("[data-ai-text]")).to_be_visible()
        new = page.locator("[data-ai-text]").inner_text()
        out["new_key"] = new != first
        out["old_until_new_used"] = _use(server.base_url, first)
        out["new_used"] = _use(server.base_url, new)
        page.get_by_role("tab", name="API keys").click()
        rows = page.locator("#pane table tbody tr")
        expect(rows).to_have_count(1)
        show = page.get_by_role("button", name="Show revoked (1)")
        expect(show).to_be_visible()
        show.click()
        expect(rows).to_have_count(2)
        out["dead_row"] = rows.nth(1).inner_text()
        expect(page.get_by_role("button", name="Hide revoked")).to_be_visible()
        browser.close()
    return out


async def test_a_second_press_keeps_the_key_and_replace_asks_first(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _press(unlocked))
    assert out["used"] == 200
    assert out["text_after_second_press"] == 0
    assert out["cancelled_kept"] is True
    assert out["new_key"] is True
    assert out["old_until_new_used"] == 200 and out["new_used"] == 200
    assert "Revoked" in out["dead_row"]
