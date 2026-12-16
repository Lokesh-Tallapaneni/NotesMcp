# ruff: noqa: F811
"""C28: Projects has a filter box and a star per row; starred projects are the sidebar's list."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
ROWS = "#list tbody tr"


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        expect(page.locator(ROWS)).to_have_count(3)
        page.get_by_label("Filter projects").fill("gam")
        expect(page.locator(ROWS)).to_have_count(1)
        out["filtered"] = page.locator(ROWS).inner_text()
        page.get_by_label("Filter projects").fill("zzz")
        out["none"] = page.locator("#list").inner_text()
        page.get_by_label("Filter projects").fill("")
        expect(page.locator(ROWS)).to_have_count(3)
        star = page.get_by_role("button", name="Star Gamma")
        box = star.bounding_box()
        out["star_size"] = (box or {"width": 0})["width"], (box or {"height": 0})["height"]
        star.click()
        expect(page.locator(".toast.show", has_text="Starred: Gamma")).to_be_visible()
        expect(page.locator("#side-projects")).to_have_text("Gamma")
        out["pressed"] = page.get_by_role("button", name="Unstar Gamma").get_attribute(
            "aria-pressed"
        )
        page.goto(f"{seeded.base_url}/today")
        expect(page.locator("#side-projects")).to_have_text("Gamma")
        page.goto(f"{seeded.base_url}/projects")
        page.get_by_role("button", name="Unstar Gamma").click()
        toast = page.locator(".toast.show", has_text="Unstarred: Gamma")
        expect(toast).to_be_visible()
        toast.get_by_role("button", name="Undo").click()
        expect(page.get_by_role("button", name="Unstar Gamma")).to_be_visible()
        expect(page.locator("#side-projects")).to_have_text("Gamma")
        browser.close()
    return out


async def test_projects_filter_and_stars_reach_the_sidebar(seeded: Seeded) -> None:
    alpha = await seeded.svc.create_project("Alpha")
    await seeded.svc.create_project("Beta", alpha.id)
    await seeded.svc.create_project("Gamma")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert "Gamma" in out["filtered"] and "Alpha" not in out["filtered"]
    assert 'No projects match "zzz".' in out["none"]
    assert out["star_size"][0] >= 24 and out["star_size"][1] >= 24
    assert out["pressed"] == "true"
