# ruff: noqa: F811
"""A list says its count once through the hidden status line, not row by row (WEB-001)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _status(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        status = page.locator("#sr-status")
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        expect(status).to_contain_text(" open")
        out["tasks"] = status.inner_text()
        out["live_lists"] = page.evaluate(
            "[...document.querySelectorAll('[aria-live]')].map(e => e.id || e.className)"
        )
        out["status_matches_count"] = page.locator("#sub").inner_text().strip() == out["tasks"]
        page.keyboard.press("j")
        page.keyboard.press("j")
        page.wait_for_timeout(600)
        out["after_moving"] = status.inner_text()
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        title = page.locator("#cal-title")
        expect(title).not_to_be_empty()
        expect(status).to_contain_text(title.inner_text())
        out["upcoming"] = status.inner_text()
        out["upcoming_title"] = title.inner_text()
        browser.close()
    return out


async def test_a_list_says_its_count_once_and_not_on_each_step(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _status(seeded))
    assert out["status_matches_count"], out
    # Only the toast stack and the status line are live; the list itself is not.
    assert sorted(out["live_lists"]) == ["sr-status", "toast-stack"], out
    # J and K move the cursor without a new announcement.
    assert out["after_moving"] == out["tasks"], out
    # A step on Upcoming says where it is now, then the count.
    assert out["upcoming"].startswith(out["upcoming_title"] + ". "), out
