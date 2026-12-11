# ruff: noqa: F811
"""Toasts are read out from the first, stay while focused, and Z runs Undo (STA-1, STA-2)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _toasts(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_load_state("networkidle")
        # The live region is in the page before any toast, so the first one is read out.
        out["region_at_load"] = page.evaluate(
            """() => [...document.querySelectorAll('.toast-stack')].map(s =>
                 [s.getAttribute('role'), s.getAttribute('aria-live'), s.children.length])"""
        )
        page.evaluate("NM.TOAST_TIMING.action = 400")
        page.evaluate("window.undone = 0")
        page.evaluate("NM.toast('Completed: Pay rent', () => { window.undone += 1; })")
        out["regions_after_toast"] = page.locator(".toast-stack").count()
        toast = page.locator(".toast.show")
        toast.hover()
        toast.get_by_role("button", name="Undo").focus()
        page.mouse.move(5, 5)  # the pointer leaves while focus stays on Undo
        page.wait_for_timeout(1000)
        out["kept_while_focused"] = toast.count()
        page.locator("body").focus()
        page.evaluate("document.activeElement.blur()")
        expect(page.locator(".toast")).to_have_count(0, timeout=3000)
        page.evaluate("NM.toast('Archived: Old plan', () => { window.undone += 1; })")
        page.locator(".toast.show").wait_for()
        page.keyboard.press("z")
        expect(page.locator(".toast")).to_have_count(0)
        out["undone"] = page.evaluate("window.undone")
        page.evaluate("NM.toast('Saved')")
        page.keyboard.press("z")
        out["plain_toast_kept"] = page.locator(".toast.show").count()
        browser.close()
    return out


async def test_toasts_are_announced_held_under_focus_and_undone_with_z(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _toasts(seeded))
    assert out["region_at_load"] == [["status", "polite", 0]], out
    assert out["regions_after_toast"] == 1, out
    assert out["kept_while_focused"] == 1, out
    assert out["undone"] == 1, out
    assert out["plain_toast_kept"] == 1, out
