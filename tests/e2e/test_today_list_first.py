# ruff: noqa: F811
"""C8: Today ends with its lists; the week's figures and the charts live on Insights."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _pages(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        view = page.request.get(f"{base}/api/ui/tasks/view", headers=HDR).json()
        page.request.patch(
            f"{base}/api/v1/items/{view['items'][0]['id']}", data={"done": True}, headers=HDR
        )
        open_now = page.request.get(f"{base}/api/ui/tasks/view", headers=HDR).json()["tab_counts"][
            "all"
        ]
        page.goto(f"{base}/today")
        page.locator("#act .task, #act .empty").first.wait_for()
        out["figures_on_today"] = [
            sel
            for sel in ("#week-sec", "#more-today", "#chart", "#proj")
            if page.locator(sel).count()
        ]
        link = page.get_by_role("link", name="This week's figures")
        out["link"] = link.get_attribute("href")
        link.click()
        page.wait_for_url("**/insights")
        week = page.get_by_role("region", name="Last 7 days")
        expect(week.locator("[data-week=open]")).to_have_text(str(open_now))
        # Done comes from its own request; wait for a count, not the placeholder.
        expect(week.locator("[data-week=done]")).to_have_text(re.compile(r"^[1-9]\d*$"))
        out["done"] = week.locator("[data-week=done]").inner_text()
        out["labels"] = week.locator(".meta.label").all_inner_texts()
        browser.close()
    return out


async def test_today_ends_with_its_lists_and_insights_holds_the_week(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _pages(seeded))
    assert out["figures_on_today"] == []
    assert out["link"] == "/insights"
    assert int(out["done"]) >= 1
    assert out["labels"] == ["Done", "Created", "Open", "Overdue"]
