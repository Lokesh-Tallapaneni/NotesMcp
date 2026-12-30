# ruff: noqa: E501, F811
"""E6 in a browser: long titles wrap instead of clipping; the phone + button leaves the last row clear (design E06)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

LONG = "Finalize vendor contract with the regional distributor before quarter end"


def _flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.wait_for_selector("#title:not([disabled])")
        box = page.evaluate(
            "(() => { const t = document.getElementById('title'); return [t.scrollHeight, t.clientHeight, t.getBoundingClientRect().height]; })()"
        )
        out["title_fits"] = box[0] <= box[1] + 1
        out["title_lines"] = round(box[2] / 36)
        page.locator("#title").fill(LONG + " and sign it")
        # The next page is opened once the new title is saved.
        with page.expect_response(lambda r: r.request.method == "PATCH" and r.ok):
            page.locator("#title").press("Enter")
        expect(page.locator("#title")).not_to_be_focused()
        out["enter_kept_one_line_break"] = "\n" not in page.locator("#title").input_value()
        page.goto(f"{seeded.base_url}/upcoming")
        # A phone opens on Agenda; the month grid's chips still wrap when Month is chosen.
        out["phone_mode"] = page.locator("[data-cal-mode][aria-pressed=true]").inner_text()
        page.locator("[data-cal-mode=month]").click()
        chip = page.locator(".cal-chip", has_text="Finalize vendor").first
        expect(chip).to_be_visible()
        out["chip_tip"] = chip.get_attribute("title")
        out["chip_lines"] = chip.evaluate(
            "e => Math.round(e.querySelector('span').getBoundingClientRect().height / 16)"
        )
        browser.close()
    return out


async def test_s01_titles_wrap_and_chips_use_two_lines(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(
        title=LONG, is_task=True, due_at=datetime.now(UTC) + timedelta(hours=2)
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded, str(item.id)))
    assert out["title_fits"] and out["title_lines"] >= 2
    assert out["enter_kept_one_line_break"] is True
    assert out["chip_tip"] == LONG + " and sign it"
    assert out["chip_lines"] == 2 and out["phone_mode"] == "Agenda"


def _fab(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 700}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(300)
        rows = page.locator(".task[data-id]")
        last = rows.nth(rows.count() - 1).bounding_box()
        fab = page.locator(".fab").bounding_box()
        out["clear"] = (
            last is not None and fab is not None and last["y"] + last["height"] <= fab["y"] + 1
        )
        browser.close()
    return out


async def test_s02_the_plus_button_does_not_cover_the_last_row(seeded: Seeded) -> None:
    for i in range(12):
        await seeded.svc.add_item(title=f"Row {i}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _fab(seeded))
    assert out["clear"] is True
