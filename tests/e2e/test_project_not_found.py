# ruff: noqa: F811
"""An unknown project id shows one not-found state and none of the project's controls (R4W-B3)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
_CONTROLS = ("#set-target", "#post-update", "#add-task", "#h-burn", "#tiles", "#error")


def _unknown(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/01ZZZZZZZZZZZZZZZZZZZZZZZZ")
        empty = page.locator(".empty", has_text="This project does not exist")
        expect(empty).to_be_visible()
        out = {
            "link": empty.locator("a").get_attribute("href"),
            "controls": [sel for sel in _CONTROLS if page.locator(sel).is_visible()],
        }
        browser.close()
    return out


async def test_an_unknown_project_shows_only_a_not_found_state(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _unknown(seeded))
    assert out["controls"] == [] and out["link"] == "/projects", out
