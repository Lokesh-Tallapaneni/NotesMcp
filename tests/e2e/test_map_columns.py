# ruff: noqa: F811
"""The Map gives each step of a chain its own column; Fit sizes it to the panel and the zoom
you pick is there on your next visit."""

from __future__ import annotations

import asyncio
from itertools import pairwise
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

SVG = "#map-panel svg[aria-label='Dependency map']"
STEPS = ["Step one", "Step two", "Step three", "Step four", "Step five"]


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1400, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/map")
        page.wait_for_selector(SVG)
        out["heads"] = page.locator(f"{SVG} text.map-head").evaluate_all(
            "els => els.map(e => e.textContent)"
        )
        out["x"] = [
            page.locator(f"{SVG} a[aria-label^='{title}'] rect").get_attribute("x")
            for title in STEPS
        ]

        page.get_by_role("button", name="Zoom in").click()
        expect(page.locator("#zoom-pct")).to_have_text("125%")
        page.reload()
        page.wait_for_selector(SVG)
        out["kept"] = page.locator("#zoom-pct").inner_text()

        page.get_by_role("button", name="Fit").click()
        out["fit_width"] = float(page.locator(SVG).get_attribute("width") or 0)
        out["panel_width"] = page.locator("#map-panel").evaluate("e => e.clientWidth")
        out["fit_pct"] = page.locator("#zoom-pct").inner_text()
        browser.close()
    return out


async def test_each_chain_step_has_a_column_and_the_zoom_is_kept(seeded: Seeded) -> None:
    svc = seeded.svc
    items = [await svc.add_item(title=t, is_task=True) for t in STEPS]
    for blocker, blocked in pairwise(items):
        await svc.add_dependency(blocker.id, blocked.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    # Every step its own column, left to right; it was three columns with the last three stacked.
    assert len(set(out["x"])) == len(STEPS) and out["x"] == sorted(out["x"], key=float), out
    assert out["heads"][:2] == ["Can start now or in progress", "Waiting"]
    assert out["heads"][-1] == "Waiting · step 5", out
    assert out["kept"] == "125%"
    assert out["fit_width"] <= out["panel_width"] and out["fit_pct"] != "125%", out
