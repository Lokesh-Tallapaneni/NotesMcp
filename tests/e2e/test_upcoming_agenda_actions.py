# ruff: noqa: F811
"""C21: Agenda has no repeated side list and its rows complete and reschedule; Week shows all."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _agenda(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
        ).new_page()
        page.goto(f"{seeded.base_url}/upcoming")
        page.locator("[data-cal-mode='week']").click()
        cell_chips = page.locator(".cal-chip", has_text="Week pile")
        expect(page.locator("[data-cal-mode='week']")).to_have_attribute("aria-pressed", "true")
        expect(cell_chips).to_have_count(5)
        out["week_chips"] = cell_chips.count()
        out["week_more"] = page.locator(".cal-cell .meta", has_text="more").count()
        page.locator("[data-cal-mode='agenda']").click()
        rows = page.locator("#cal .cal-agenda .row", has_text="Agenda done")
        expect(rows).to_have_count(1)
        page.get_by_role("button", name="Complete: Agenda done").click()
        expect(page.locator(".toast.show", has_text="Agenda done")).to_contain_text("Completed")
        expect(rows).to_have_count(0)
        # The row menu offers the day; a finished row hands the keyboard to the next one.
        out["focus_moved_on"] = page.evaluate(
            "!!document.activeElement.closest('.cal-agenda .row')"
        )
        page.get_by_role("button", name="Actions for Agenda move").click()
        page.get_by_role("menuitem", name="Pick a date").click()
        menu = page.locator("#date-menu")
        expect(menu).to_be_visible()
        menu.locator(".dp-day:not(.out)").nth(20).click()
        expect(page.locator(".toast.show", has_text="Agenda move")).to_contain_text("Moved to")
        browser.close()
    return out


async def test_agenda_rows_complete_and_reschedule_and_week_shows_every_task(
    seeded: Seeded,
) -> None:
    soon = datetime.now(UTC) + timedelta(days=1)
    await seeded.svc.add_item(title="Agenda done", is_task=True, due_at=soon)
    await seeded.svc.add_item(title="Agenda move", is_task=True, due_at=soon)
    for n in range(5):
        await seeded.svc.add_item(title=f"Week pile {n}", is_task=True, due_at=datetime.now(UTC))
    out = await asyncio.to_thread(_in_browser_thread, lambda: _agenda(seeded))
    assert out["week_chips"] == 5 and out["week_more"] == 0
    assert out["focus_moved_on"] is True


def _views(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        pressed = page.locator("[data-cal-mode][aria-pressed=true]")
        page.goto(f"{seeded.base_url}/upcoming")
        expect(page.locator(".cal-agenda")).to_be_visible()
        out: dict[str, Any] = {"first": pressed.inner_text()}
        out["days"] = page.locator(".ag-date").first.inner_text().split("\n")[0]
        out["shown_once"] = page.get_by_role("link", name="Said once").count()
        page.locator("[data-cal-mode=week]").click()
        expect(page.locator(".cal-grid")).to_be_visible()
        page.goto(f"{seeded.base_url}/upcoming")
        expect(page.locator(".cal-grid")).to_be_visible()
        out["again"] = pressed.inner_text()
        browser.close()
    return out


async def test_upcoming_opens_on_the_agenda_then_the_way_it_was_left(seeded: Seeded) -> None:
    noon = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    await seeded.svc.add_item(title="Said once", is_task=True, due_at=noon)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _views(seeded))
    assert out == {"first": "Agenda", "days": "Today", "shown_once": 1, "again": "Week"}
