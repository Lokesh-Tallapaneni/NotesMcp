# ruff: noqa: F811
"""Upcoming month: days are labelled groups, not a fake grid; "+N more" shows the rest (WEB-009)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _month(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        page.locator(".cal-grid").wait_for()
        day = page.get_by_role("group", name="5 tasks")
        out: dict[str, Any] = {"grids": page.locator("[role=grid]").count(), "days": day.count()}
        out["shown"] = day.locator(".cal-chip").count()
        more = day.get_by_role("button", name="+2 more")
        more.click()
        out["opened"] = day.locator(".cal-chip").count()
        out["focus"] = page.evaluate("() => document.activeElement.textContent")
        day.get_by_role("button", name="Show less").click()
        out["folded"] = day.locator(".cal-chip").count()
        out["back_on"] = page.evaluate("() => document.activeElement.textContent")
        browser.close()
        return out


async def test_a_busy_day_shows_all_its_tasks_on_request(seeded: Seeded) -> None:
    noon = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    for n in range(5):
        await seeded.svc.add_item(title=f"Busy {n}", is_task=True, due_at=noon)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _month(seeded))
    assert (out["grids"], out["days"], out["shown"]) == (0, 1, 3), out
    assert out["opened"] == 5 and out["focus"].startswith("Busy"), out
    assert out["folded"] == 3 and out["back_on"] == "+2 more", out
