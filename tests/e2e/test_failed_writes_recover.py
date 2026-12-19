# ruff: noqa: F811
"""A control disabled while its write runs comes back when the write fails, so it can be retried."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _refuse(route: Any) -> None:
    route.fulfill(status=503, content_type="application/json", body='{"error": "unavailable"}')


def _star_after_a_failure(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        star = page.locator("#list tr", has_text="Starrable").locator("[data-star]")
        page.route("**/star", _refuse)
        star.click()
        # The failure is a toast, like every other failed action.
        expect(page.locator(".toast.show").last).to_be_visible()
        expect(star).to_be_enabled()
        out = {"pressed": star.get_attribute("aria-pressed")}
        page.unroute("**/star")
        star.click()
        expect(page.locator(".toast.show", has_text="Starred: Starrable")).to_be_visible()
        # Nothing on the page goes on saying it failed once the retry worked.
        out["left"] = page.evaluate(
            "() => [...document.querySelectorAll('[role=alert]')]"
            ".filter((el) => !el.closest('.toast') && el.textContent.trim())"
            ".map((el) => el.textContent.trim())"
        )
        browser.close()
    return out


async def test_the_star_button_comes_back_after_a_failed_write(seeded: Seeded) -> None:
    await seeded.svc.create_project("Starrable")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _star_after_a_failure(seeded))
    assert out["pressed"] == "false"
    assert out["left"] == [], out
