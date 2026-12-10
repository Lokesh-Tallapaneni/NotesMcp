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
        out["rows"] == 8 and out["more"].startswith("Show 17 more") and out["rows_after_more"] == 25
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


def _cls_per_page(seeded: Seeded, paths: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.add_init_script("(" + OBSERVER + ")()")
        for path in paths:
            page.goto(f"{seeded.base_url}{path}")
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(800)
            out[path] = [round(page.evaluate("window.__cls"), 3), page.evaluate("window.__who")[:6]]
        browser.close()
    return out


async def test_list_pages_and_the_sidebar_do_not_move_after_they_appear(seeded: Seeded) -> None:
    from notesmcp.security import api_keys as ak

    proj = await seeded.svc.create_project("Shift project")
    for i in range(8):
        await seeded.svc.add_item(title=f"Shift {i}", is_task=True, project_id=proj.id, tags=["s"])
    await ak.mint(seeded.svc.cache, label="Claude laptop", scope="write", kind="agent")
    paths = ["/projects", f"/projects/{proj.id}", "/agents", "/tags", "/activity", "/inbox"]
    out = await asyncio.to_thread(_in_browser_thread, lambda: _cls_per_page(seeded, paths))
    moved = {path.split("/")[1]: v for path, v in out.items() if v[0] > 0.02}
    assert not moved, str(moved)


def _offline_chip(seeded: Seeded, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": width, "height": 900})
        page = context.new_page()
        page.goto(f"{seeded.base_url}/tasks")
        expect(page.locator(".task[data-id]").first).to_be_visible()
        before = page.locator("h1.page-title").bounding_box()["y"]
        context.set_offline(True)
        page.evaluate("window.dispatchEvent(new Event('offline'))")
        expect(page.locator("#offline")).to_be_visible()
        out = {
            "moved": page.locator("h1.page-title").bounding_box()["y"] - before,
            "chip_height": page.locator("#offline").bounding_box()["height"],
        }
        context.set_offline(False)
        browser.close()
        return out


@pytest.mark.parametrize("width", [1280, 390])
async def test_the_offline_chip_never_pushes_the_title(seeded: Seeded, width: int) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _offline_chip(seeded, width))
    assert out["moved"] == 0 and out["chip_height"] <= 32, out


def _side_sources(seeded: Seeded) -> list[float]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.add_init_script(
            "document.addEventListener('DOMContentLoaded', () => { window.__first ="
            " document.getElementById('side-sources').getBoundingClientRect().height; });"
        )
        page.goto(f"{seeded.base_url}/today")
        page.locator("#side-sources .src-row").first.wait_for()
        out = [
            page.evaluate("window.__first"),
            page.evaluate("document.getElementById('side-sources').getBoundingClientRect().height"),
        ]
        browser.close()
        return out


async def test_the_sidebar_sources_keep_their_height_while_they_load(seeded: Seeded) -> None:
    first, loaded = await asyncio.to_thread(_in_browser_thread, lambda: _side_sources(seeded))
    assert first == loaded, (first, loaded)
