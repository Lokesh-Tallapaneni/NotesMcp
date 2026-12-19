# ruff: noqa: F811, E501
"""A Tree refresh reads every open row together and draws once (WEB-207)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Each redraw replaces the tree's table, so counting new tables counts the redraws.
COUNT_REDRAWS = """() => { window.__redraws = 0;
  new MutationObserver((list) => list.forEach((m) => m.addedNodes.forEach((n) => {
    if (n.nodeType === 1 && n.querySelector && n.querySelector('table.tree-grid')) window.__redraws++; })))
    .observe(document.getElementById('view'), { childList: true }); }"""


def _refresh(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tree")
        expect(page.get_by_text("Step 3", exact=True)).to_be_visible()
        page.wait_for_timeout(500)
        page.evaluate(COUNT_REDRAWS)
        page.evaluate("() => NM.live.refreshAll()")
        page.wait_for_timeout(1500)
        out = {
            "redraws": page.evaluate("() => window.__redraws"),
            "steps": page.get_by_text("Step", exact=False).count(),
        }
        browser.close()
        return out


async def test_a_tree_refresh_draws_once(seeded: Seeded) -> None:
    for n in range(4):
        epic = await seeded.svc.add_item(title=f"Epic {n}", is_task=True)
        step = await seeded.svc.add_item(title=f"Step {n}", is_task=True)
        await seeded.svc.set_parent(step.id, epic.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _refresh(seeded))
    # Before, the root and each of the four open rows redrew the tree, five times in a row.
    assert out["redraws"] == 1, out
    assert out["steps"] >= 4, out
