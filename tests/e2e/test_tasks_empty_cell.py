# ruff: noqa: F811
"""An Insights cell with no tasks says Nothing matches and names the cell, not No tasks yet."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _empty_cell(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks?tag=nosuch&tab=all&label=%23nosuch")
        empty = page.locator("#list .empty")
        expect(empty).to_be_visible()
        out = {"text": empty.inner_text()}
        page.locator("#clear-filters").click()
        expect(page.locator("#list .task").first).to_be_visible()
        browser.close()
    return out


async def test_an_empty_cell_says_nothing_matches_with_the_cell(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Some other task", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _empty_cell(seeded))
    assert "Nothing matches" in out["text"] and "#nosuch" in out["text"], out
