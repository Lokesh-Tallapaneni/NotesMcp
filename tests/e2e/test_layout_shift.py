# ruff: noqa: E501, F811
"""B13 / M-13: Today with a populated list does not jump while it loads (cumulative layout shift)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

OBSERVER = """() => { window.__cls = 0; window.__who = []; new PerformanceObserver((list) => { for (const e of list.getEntries()) if (!e.hadRecentInput) { window.__cls += e.value; for (const src of e.sources || []) window.__who.push([Math.round(e.value * 1000) / 1000, (src.node && (src.node.id || src.node.className || src.node.tagName)) || '?']); } }).observe({ type: 'layout-shift', buffered: true }); }"""


def _measure(seeded: Seeded, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.add_init_script("(" + OBSERVER + ")()")
        for visit in ("first", "second"):
            page.goto(f"{seeded.base_url}/today")
            expect(page.locator("#act .row").first).to_be_visible()
            page.wait_for_timeout(1200)
            out[visit] = round(page.evaluate("window.__cls"), 3)
        out["rows"] = page.locator("#act .row").count()
        out["more"] = page.locator("#act-more").inner_text()
        page.locator("#act-more").click()
        out["rows_after_more"] = page.locator("#act .row").count()
        browser.close()
    return out


@pytest.mark.parametrize("width", [1280, 390])
async def test_today_does_not_shift_while_it_loads(seeded: Seeded, width: int) -> None:
    for i in range(25):
        await seeded.svc.add_item(
            title=f"Shift task {i}",
            is_task=True,
            due_at=datetime.now(UTC) - timedelta(days=1, hours=i),
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _measure(seeded, width))
    assert (
        out["rows"] == 8 and out["more"].startswith("Show 17 more") and out["rows_after_more"] == 16
    )
    assert out["second"] < 0.1, out
    assert out["first"] < 0.1, out


def _first_load(seeded: Seeded, path: str, width: int) -> float:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.add_init_script("(" + OBSERVER + ")()")
        page.goto(f"{seeded.base_url}{path}")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1200)
        cls = float(page.evaluate("window.__cls"))
        browser.close()
    return round(cls, 3)


@pytest.mark.parametrize("width", [1280, 390])
async def test_insights_and_the_item_page_do_not_shift_while_they_load(
    seeded: Seeded, width: int
) -> None:
    home = await seeded.svc.create_project("Shift home")
    for i in range(30):
        await seeded.svc.add_item(title=f"Shift row {i}", is_task=True, project_id=home.id)
    item = await seeded.svc.add_item(title="Long one", is_task=True, body="line\n\n" * 200)
    for path in ("/insights", f"/item/{item.id}"):
        cls = await asyncio.to_thread(
            _in_browser_thread, lambda p=path: _first_load(seeded, p, width)
        )
        assert cls < 0.1, (path, cls)


def _title_height(seeded: Seeded, item_id: str) -> int:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#title")).to_have_value("A title that must show")
        height = int(page.evaluate("document.getElementById('title').offsetHeight"))
        browser.close()
    return height


async def test_the_item_title_is_sized_after_the_page_is_shown(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="A title that must show", is_task=True)
    height = await asyncio.to_thread(_in_browser_thread, lambda: _title_height(seeded, item.id))
    assert height > 20


def _archive_select(seeded: Seeded) -> dict[str, float]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/archive")
        box = page.locator("input[data-pick]").first
        box.wait_for()
        before = float(
            page.evaluate("document.querySelector('#list tbody tr').getBoundingClientRect().top")
        )
        box.check()
        expect(page.locator("#bulk")).to_be_visible()
        after = float(
            page.evaluate("document.querySelector('#list tbody tr').getBoundingClientRect().top")
        )
        browser.close()
    return {"before": before, "after": after}


async def test_selecting_in_the_archive_does_not_move_the_list(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Archived one", is_task=True)
    await seeded.svc.archive_item(item.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive_select(seeded))
    assert out["before"] == out["after"], out
