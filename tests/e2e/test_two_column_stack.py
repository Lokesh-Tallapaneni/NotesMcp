# ruff: noqa: F811
"""C36: Insights' charts and Tags' Tidy up stack below 1200 px like every other two-column page."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}
# Left edges of a .cols grid's two children: equal when they stack, different side by side.
EDGES = "(el) => [...el.children].map(c => Math.round(c.getBoundingClientRect().left))"


def _edges(seeded: Seeded, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.request.post(f"{seeded.base_url}/api/v1/tags", data={"name": "lonely"}, headers=HDR)
        page.goto(f"{seeded.base_url}/insights")
        expect(page.locator("#flow svg, #flow .empty").first).to_be_visible()
        out = {
            "insights": page.locator("section[aria-labelledby='h-flow']")
            .locator("..")
            .evaluate(EDGES)
        }
        page.goto(f"{seeded.base_url}/tags")
        expect(page.locator("aside", has_text="Tidy up")).to_be_visible()
        out["tags"] = page.locator("aside", has_text="Tidy up").locator("..").evaluate(EDGES)
        browser.close()
    return out


@pytest.mark.parametrize(("width", "stacked"), [(1000, True), (1280, False)])
async def test_two_columns_stack_below_the_wide_breakpoint(
    seeded: Seeded, width: int, stacked: bool
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _edges(seeded, width))
    for page, (first, second) in out.items():
        assert (first == second) is stacked, (page, out)
