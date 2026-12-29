# ruff: noqa: F811
"""Shortcut labels follow the platform and Welcome step 4 opens the palette (design C06)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _labels(seeded: Seeded, mac: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        if mac:
            ctx.add_init_script(
                "Object.defineProperty(navigator, 'platform', { get: () => 'MacIntel' })"
            )
        page = ctx.new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["sidebar"] = page.locator("#search-jump kbd").inner_text()
        out["tasks_footer"] = page.locator("[data-mod='K']").last.inner_text()
        out["all_same"] = len({e for e in page.locator("[data-mod='K']").all_inner_texts()}) == 1
        page.goto(f"{seeded.base_url}/welcome")
        expect(page.get_by_role("button", name="Try it now")).to_be_visible()
        out["step4"] = page.locator("main").inner_text()
        page.get_by_role("button", name="Try it now").click()
        expect(page.locator("#palette")).to_be_visible()
        out["palette_opened"] = True
        browser.close()
    return out


async def test_windows_and_linux_see_ctrl_everywhere(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _labels(seeded, False))
    assert (
        out["sidebar"] == "Ctrl K" and out["tasks_footer"] == "Ctrl K" and out["all_same"] is True
    )
    assert "Jump anywhere with Ctrl K" in out["step4"] and out["palette_opened"] is True


async def test_a_mac_sees_the_command_symbol_everywhere(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _labels(seeded, True))
    assert out["sidebar"] == "⌘K" and out["tasks_footer"] == "⌘K" and out["all_same"] is True
    assert "Jump anywhere with ⌘K" in out["step4"]
