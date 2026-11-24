# ruff: noqa: F811
"""The Updated notice in a real browser (design C05)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector("#capture-input")
        page.wait_for_timeout(500)
        out["new_browser_sees_nothing"] = page.locator("#whats-new").is_hidden()
        page.evaluate("localStorage.setItem('nm-seen-release', 'an older release')")
        page.reload()
        expect(page.locator("#whats-new")).to_be_visible()
        page.get_by_role("button", name="What's new").click()
        expect(page.locator("#whats-new li").first).to_be_visible()
        out["bullets"] = page.locator("#whats-new li").count()
        page.get_by_role("button", name="Got it").click()
        expect(page.locator("#whats-new")).to_be_hidden()
        page.reload()
        page.wait_for_selector("#capture-input")
        page.wait_for_timeout(500)
        out["stays_gone"] = page.locator("#whats-new").is_hidden()
        browser.close()
    return out


async def test_the_updated_notice_appears_once_after_an_update(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert (
        out["new_browser_sees_nothing"] is True
        and out["bullets"] >= 3
        and out["stays_gone"] is True
    )
