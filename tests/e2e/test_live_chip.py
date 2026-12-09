# ruff: noqa: F811
"""The "N new changes · Show" notice is a slim chip that moves nothing on the page (B-B11)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

_TOPS = """() => ({
  title: document.querySelector('.page-head h1, h1').getBoundingClientRect().top,
  row: document.querySelector('.task[data-id]').getBoundingClientRect().top,
})"""


def _measure(seeded: Seeded, width: int, height: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": height}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator(".task[data-id]").first.wait_for()
        out["before"] = page.evaluate(_TOPS)
        page.evaluate(
            "() => { const n = document.getElementById('live-note'); n.hidden = false;"
            " n.querySelector('[data-live-text]').textContent = '3 new changes'; }"
        )
        out["after"] = page.evaluate(_TOPS)
        box = page.locator("#live-note").bounding_box()
        out["chip_height"] = box["height"] if box else None
        out["show_visible"] = page.locator("#live-note [data-live-show]").is_visible()
        browser.close()
    return out


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1280, 900)])
async def test_the_change_notice_moves_neither_title_nor_rows(
    seeded: Seeded, width: int, height: int
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _measure(seeded, width, height))
    assert out["after"] == out["before"], out
    assert out["chip_height"] is not None and out["chip_height"] <= 36, out
    assert out["show_visible"], out
