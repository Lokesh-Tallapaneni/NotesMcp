# ruff: noqa: E501, F811, RUF001
"""Toasts in a real browser: close button, Esc, grouping, exit fade, pause on hover (design B02)."""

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
        page.evaluate("NM.TOAST_TIMING = { plain: 900, action: 1800, exit: 120 }")
        # close button
        page.evaluate("NM.toast('Saved one')")
        toast = page.locator(".toast.show", has_text="Saved one")
        expect(toast).to_be_visible()
        out["close_label"] = toast.get_by_role("button", name="Dismiss").get_attribute("aria-label")
        toast.get_by_role("button", name="Dismiss").click()
        expect(page.locator(".toast", has_text="Saved one")).to_have_count(0)
        # Esc closes the newest
        page.evaluate("NM.toast('older'); NM.toast('newer')")
        page.keyboard.press("Escape")
        expect(page.locator(".toast", has_text="newer")).to_have_count(0)
        out["older_left"] = page.locator(".toast", has_text="older").count()
        page.keyboard.press("Escape")
        expect(page.locator(".toast")).to_have_count(0)
        # five identical toasts group, one Undo runs all five
        page.evaluate(
            "window.undone = 0; for (let i = 0; i < 5; i++) NM.toast('Completed', () => { window.undone++; })"
        )
        grouped = page.locator(".toast", has_text="Completed")
        out["grouped_count"] = grouped.count()
        out["grouped_text"] = grouped.first.inner_text()
        grouped.first.get_by_role("button", name="Undo").click()
        expect(page.locator(".toast")).to_have_count(0)
        out["undone"] = page.evaluate("window.undone")
        # hover pauses the timer, leaving restarts it
        page.evaluate("NM.toast('Hold me')")
        held = page.locator(".toast", has_text="Hold me")
        held.hover()
        page.wait_for_timeout(1500)
        out["held_after_timeout"] = held.count()
        page.mouse.move(5, 5)
        expect(page.locator(".toast", has_text="Hold me")).to_have_count(0, timeout=3000)
        # an action toast lasts longer than a plain one
        page.evaluate("NM.toast('plain'); NM.toast('with action', () => {})")
        page.wait_for_timeout(1300)
        out["plain_gone"] = page.locator(".toast", has_text="plain").count() == 0
        out["action_still"] = page.locator(".toast", has_text="with action").count()
        browser.close()
    return out


async def test_toast_close_esc_grouping_pause_and_timing(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["close_label"] == "Dismiss"
    assert out["older_left"] == 1
    assert out["grouped_count"] == 1 and "×5" in out["grouped_text"] and out["undone"] == 5
    assert out["held_after_timeout"] == 1
    assert out["plain_gone"] is True and out["action_still"] == 1
