# ruff: noqa: F811
"""Esc closes the one thing it is for; a toast's Undo survives an Esc meant for a popover."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.get_by_role("button", name="Complete: Pay rent").click()
        toast = page.locator(".toast.show", has_text="Completed: Pay rent")
        expect(toast).to_be_visible()
        page.get_by_role("button", name="Filter", exact=True).click()
        menu = page.get_by_role("dialog", name="Filter")
        expect(menu).to_be_visible()
        page.keyboard.press("Escape")
        expect(menu).to_be_hidden()
        out = {"kept": toast.count()}
        # With nothing else open, Esc dismisses the toast.
        page.keyboard.press("Escape")
        expect(toast).to_have_count(0)
        browser.close()
        return out


async def test_escape_on_a_popover_leaves_the_undo_toast(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Pay rent", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out == {"kept": 1}, out
