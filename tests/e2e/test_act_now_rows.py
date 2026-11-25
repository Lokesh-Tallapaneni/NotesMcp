# ruff: noqa: F811
"""E5 in a browser: the status circle completes; Snooze shows on hover or focus (design E05)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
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
        row = page.locator("#act .row", has_text="Circle one").first
        expect(row).to_be_visible()
        out["text_buttons"] = [b.inner_text() for b in row.locator("button").all()]
        snooze = row.get_by_role("button", name="Snooze")
        out["opacity_rest"] = snooze.evaluate("e => getComputedStyle(e.parentElement).opacity")
        row.hover()
        page.wait_for_timeout(250)
        out["opacity_hover"] = snooze.evaluate("e => getComputedStyle(e.parentElement).opacity")
        page.mouse.move(0, 0)
        page.wait_for_timeout(250)
        # keyboard: circle, title link, then Snooze, Snooze shows on focus
        row.get_by_role("button", name="Complete").focus()
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        page.wait_for_timeout(300)
        out["focused"] = page.evaluate("document.activeElement.textContent")
        out["opacity_focus"] = snooze.evaluate("e => getComputedStyle(e.parentElement).opacity")
        # complete with the circle, then Undo
        other = page.locator("#act .row", has_text="Circle two").first
        other.get_by_role("button", name="Complete").click()
        expect(page.locator(".toast.show", has_text="Undo")).to_be_visible()
        expect(page.locator("#act .row", has_text="Circle two")).to_have_count(0)
        out["gone"] = 0
        page.locator(".toast.show").get_by_role("button", name="Undo").click()
        expect(page.locator("#act .row", has_text="Circle two")).to_have_count(1)
        browser.close()
    return out


async def test_s01_circle_completes_and_snooze_appears_on_hover_or_focus(seeded: Seeded) -> None:
    for title in ("Circle one", "Circle two"):
        await seeded.svc.add_item(
            title=title, is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["text_buttons"] == ["", "Snooze"]  # the circle has no text, only Snooze does
    assert out["opacity_rest"] == "0" and out["opacity_hover"] == "1"
    assert out["focused"] == "Snooze" and out["opacity_focus"] == "1"
    assert out["gone"] == 0
