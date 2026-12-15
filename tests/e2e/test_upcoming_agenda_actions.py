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
        # Month (the first view) shows three a day; Week, once drawn, shows all five.
        expect(page.locator("[data-cal-mode='week']")).to_have_attribute("aria-pressed", "true")
        expect(cell_chips).to_have_count(5)
        out["week_chips"] = cell_chips.count()
        out["week_more"] = page.locator(".cal-cell .meta", has_text="more").count()
        page.locator("[data-cal-mode='agenda']").click()
        rows = page.locator("#cal .cal-agenda .row", has_text="Agenda done")
        expect(rows).to_have_count(1)
        out["side_list"] = page.get_by_role("heading", name="Next 14 days").count()
        page.get_by_role("button", name="Complete: Agenda done").click()
        expect(page.locator(".toast.show", has_text="Agenda done")).to_contain_text("Completed")
        expect(rows).to_have_count(0)
        page.get_by_role("button", name="Reschedule: Agenda move").click()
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
    assert out["side_list"] == 0
