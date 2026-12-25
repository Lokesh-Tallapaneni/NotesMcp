# ruff: noqa: F811
"""Close the day shows at most a screenful per list and links to the rest (B-B14)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _dialog(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.locator("#close-day").click()
        dlg = page.locator("#close-dialog")
        expect(dlg.locator("h3", has_text="Set for tomorrow")).to_be_visible()
        out["rows"] = dlg.locator("#close-body li").count()
        out["more"] = dlg.locator("#close-body a", has_text="more").all_inner_texts()
        out["more_href"] = dlg.locator("#close-body a", has_text="more").first.get_attribute("href")
        out["heading"] = dlg.locator("h3", has_text="Set for tomorrow").inner_text()
        out["open_heading"] = dlg.locator("h3", has_text="Still open from today").inner_text()
        out["open_more"] = dlg.locator("#close-body a[href='/today']").all_inner_texts()
        browser.close()
    return out


async def test_a_long_list_is_capped_and_links_to_the_rest(seeded: Seeded) -> None:
    day = seeded.svc.local_day
    noon = day.start_of(day.today() + timedelta(days=1)) + timedelta(hours=12)
    for n in range(45):
        await seeded.svc.add_item(title=f"Tomorrow task {n}", is_task=True, due_at=noon)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialog(seeded))
    total = int(out["heading"].split()[-1])
    assert total >= 45
    assert out["rows"] <= 3 * 20
    assert out["more"] == [f"Show {total - 20} more"] and out["more_href"] == "/upcoming", out


async def test_old_overdue_tasks_are_counted_past_the_rows_the_server_sends(
    seeded: Seeded,
) -> None:
    """The server lists at most ACT_NOW_OVERDUE_SHOWN overdue tasks and sends the total (S2-01);
    the heading and the "more" link count every one."""
    day = seeded.svc.local_day
    long_ago = day.start_of(day.today() - timedelta(days=40))
    for n in range(130):
        await seeded.svc.add_item(title=f"Old task {n}", is_task=True, due_at=long_ago)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialog(seeded))
    total = int(out["open_heading"].split()[-1])
    assert total >= 130, out
    assert out["open_more"] == [f"Show {total - 20} more"], out
