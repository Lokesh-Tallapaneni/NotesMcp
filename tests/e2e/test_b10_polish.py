# ruff: noqa: E501, F811
"""B10: a synced chip springs back, the palette opens at once, source tags use a CSS tooltip, Tasks pages (design B10)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        # palette: no entry animation
        page.goto(f"{seeded.base_url}/today")
        page.keyboard.press("Control+k")
        expect(page.locator("#palette")).to_be_visible()
        out["palette_animation"] = page.evaluate(
            "getComputedStyle(document.getElementById('palette')).animationName"
        )
        page.keyboard.press("Escape")
        # tasks: tags have no native tooltip, paging works
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        # one source draws no chip, so draw one the way a two-source setup would
        page.evaluate(
            "NM.sourceNames = ['local', 'github']; document.querySelector('.task').insertAdjacentHTML('beforeend', NM.srcTag('local', ''))"
        )
        out["native_titles"] = page.locator(".task .src-tag[title]").count()
        out["tag_name"] = page.locator(".task .src-tag").first.get_attribute("aria-label")
        out["rows_first"] = page.locator(".task[data-id]").count()
        out["more_button"] = page.locator("#show-more").count()
        browser.close()
    return out


async def test_palette_is_instant_and_source_tags_are_not_native_tooltips(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["palette_animation"] == "none"
    assert out["native_titles"] == 0 and out["tag_name"]
    assert out["more_button"] == 0 and out["rows_first"] == 3


def _paging(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["first"] = page.locator(".task[data-id]").count()
        out["label"] = page.locator("#show-more").inner_text()
        out["shown"] = page.locator(".load-more .meta").inner_text()
        page.locator("#show-more").click()
        out["second"] = page.locator(".task[data-id]").count()
        out["more_after"] = page.locator("#show-more").count()
        # The search runs on the server.
        with page.expect_response(lambda r: "/api/ui/tasks/view" in r.url):
            page.fill("#filter", "Bulk task 1")
        page.wait_for_timeout(150)
        out["filtered"] = page.locator(".task[data-id]").count()
        browser.close()
    return out


async def test_tasks_render_100_rows_then_show_more(seeded: Seeded) -> None:
    for i in range(130):
        await seeded.svc.add_item(title=f"Bulk task {i}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _paging(seeded))
    assert out["first"] == 100 and out["label"].startswith("Show 33 more")
    assert "100 of 133" in out["shown"]
    assert out["second"] == 133 and out["more_after"] == 0
    assert 0 < out["filtered"] < 100


def _spring(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        chip = page.locator(".cal-chip.locked").first
        chip.wait_for()
        chip.evaluate(
            "c => c.dispatchEvent(new DragEvent('dragstart', { bubbles: true, cancelable: true, dataTransfer: new DataTransfer() }))"
        )
        expect(page.locator(".toast.show", has_text="at their source")).to_be_visible()
        out["spring"] = chip.evaluate("c => c.classList.contains('spring')")
        out["locked_id"] = chip.get_attribute("data-id")
        out["github_draggable"] = page.locator('.cal-chip[data-id="gh-chip"]').get_attribute(
            "draggable"
        )
        browser.close()
    return out


async def test_a_synced_chip_springs_back_and_says_why(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Synced chip", is_task=True)
    await seeded.svc._cache.upsert_item(
        id="gh-chip",
        source="github",
        external_id="o/r#9",
        title="GitHub chip",
        is_task=True,
        due_at=datetime.now().astimezone(),
    )
    # a blob store cannot set a due date, so its chip stays locked
    await seeded.svc._cache.upsert_item(
        id="dbx-chip",
        source="dropbox",
        external_id="/notes/chip.md",
        title="Dropbox chip",
        is_task=True,
        due_at=datetime.now().astimezone(),
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _spring(seeded))
    assert out["spring"] is True and item
    assert out["locked_id"] == "dbx-chip"
    assert out["github_draggable"] == "true"
