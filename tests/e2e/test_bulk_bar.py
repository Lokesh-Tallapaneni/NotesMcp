"""The bulk bar stays off the header, Escape lets go of a selection, and it names hidden picks."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_records_ui import world  # noqa: E402, F401
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Does the bar's box meet the title's or any header action's box?
COVERS_HEAD = """(bar) => {
  const b = document.querySelector(bar).getBoundingClientRect();
  return [...document.querySelectorAll('.page-head :is(h1, .btn, input, select)')]
    .filter((e) => { const r = e.getBoundingClientRect();
      return r.width && r.left < b.right && r.right > b.left
        && r.top < b.bottom && r.bottom > b.top; })
    .map((e) => (e.textContent || e.getAttribute('aria-label') || e.tagName).trim().slice(0, 20));
}"""


def _tasks(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        rows = page.locator(".task[data-id]", has_text="Bulk plain")
        expect(rows.first).to_be_visible()
        rows.nth(0).locator("input[type=checkbox]").check()
        rows.nth(1).locator("input[type=checkbox]").check()
        expect(page.locator("#bulk")).to_be_visible()
        out["covers"] = page.evaluate(COVERS_HEAD, "#bulk")
        page.get_by_role("tab", name="Overdue").click()
        expect(page.locator(".task[data-id]", has_text="Bulk late").first).to_be_visible()
        out["off_screen"] = page.locator("#bulk-n").inner_text()
        page.get_by_role("tab", name="All open").click()
        expect(rows.first).to_be_visible()
        page.locator("body").press("Escape")
        out["after_escape"] = [
            page.locator("#bulk").is_visible(),
            page.locator(".task[data-id] input[type=checkbox]:checked").count(),
        ]
        browser.close()
    return out


async def test_the_tasks_bulk_bar_stays_off_the_header_and_lets_go_on_escape(
    seeded: Seeded,  # noqa: F811
) -> None:
    for i in range(3):
        await seeded.svc.add_item(title=f"Bulk plain {i}", is_task=True)
        await seeded.svc.add_item(
            title=f"Bulk late {i}", is_task=True, due_at=datetime.now(UTC) - timedelta(days=2)
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks(seeded))
    assert out == {
        "covers": [],
        "off_screen": "2 selected, 2 not shown",
        "after_escape": [False, 0],
    }


def _records(base: str, project: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{base}/records/{project}/Company")
        rows = page.locator("#records-body tbody tr")
        expect(rows.first).to_be_visible()
        rows.nth(0).locator("[data-pick]").click()
        expect(page.locator("#rec-bulk")).to_be_visible()
        bar = page.locator("#rec-bulk").bounding_box()
        clear = page.locator('[data-rbulk="clear"]').bounding_box()
        count = page.locator("#rec-bulk-n").bounding_box()
        out = {
            "covers": page.evaluate(COVERS_HEAD, "#rec-bulk"),
            "clear_near_count": clear["x"] - (count["x"] + count["width"]) < 600,
            "bar_width": bar["width"] < 900,
        }
        browser.close()
        return out


async def test_the_records_bulk_bar_leaves_the_type_name_and_tools_in_view(world: Any) -> None:  # noqa: F811
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _records(world.base_url, world.project)
    )
    assert out == {"covers": [], "clear_near_count": True, "bar_width": True}
