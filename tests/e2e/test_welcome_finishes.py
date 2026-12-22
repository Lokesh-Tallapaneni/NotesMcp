# ruff: noqa: F811
"""C19: Welcome can finish: search opened, any agent connected, the source step skipped."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _finish(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(f"{base}/api/v1/items", data={"title": "First"}, headers=HDR)
        page.goto(f"{base}/welcome")
        sub = page.locator("#sub")
        expect(sub).to_have_text("1 of 4 done")
        page.get_by_role("button", name="Try it now").click()
        expect(page.locator("#palette")).to_be_visible()
        page.keyboard.press("Escape")
        expect(sub).to_have_text("2 of 4 done")
        page.request.post(
            f"{base}/api/v1/messages/peers/me", data={"display_name": "Helper"}, headers=HDR
        )
        page.reload()
        expect(sub).to_have_text("3 of 4 done")
        page.get_by_role("button", name="Skip this step").click()
        done = page.get_by_role("heading", name="You're set up")
        expect(done).to_be_visible()
        out["checklist_gone"] = page.locator(".welcome-steps").count() == 0
        out["panel"] = page.locator("main").inner_text()
        page.reload()
        expect(done).to_be_visible()
        browser.close()
    return out


async def test_welcome_finishes_when_every_step_is_done_or_skipped(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _finish(seeded))
    assert out["checklist_gone"] is True
    assert "Connect a source any time" in out["panel"]
