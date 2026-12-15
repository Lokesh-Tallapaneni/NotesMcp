# ruff: noqa: F811
"""C34: Insights keys projects by id, names weeks by date, and every count opens its tasks."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

DATA_API, WEB_API = "Data \u203a API", "Web \u203a API"


async def _seed(seeded: Seeded) -> None:
    svc = seeded.svc
    data, web = await svc.create_project("Data"), await svc.create_project("Web")
    one = await svc.create_project("API", data.id)
    two = await svc.create_project("API", web.id)
    now = svc.local_day.now()
    late = await svc.add_item(title="Late API task", is_task=True, project_id=one.id)
    await svc.set_due(late.id, now - timedelta(days=2))
    for n in range(3):
        await svc.add_item(title=f"Web API task {n}", is_task=True, project_id=two.id)
    sleeps = await svc.add_item(title="Sleeping API task", is_task=True, project_id=two.id)
    await svc.snooze(sleeps.id, now + timedelta(days=3))
    for days in (21, 7):
        item = await svc.add_item(title=f"Due in {days}", is_task=True, project_id=one.id)
        await svc.set_due(item.id, now + timedelta(days=days))


def _drill(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/insights")
        expect(page.locator("#pivot tbody tr").first).to_be_visible()
        out: dict[str, Any] = {}
        names = page.locator("#pivot tbody tr td:first-child").all_inner_texts()
        out["api_rows"] = [n for n in names if "API" in n]
        out["export_in_open"] = page.locator("#open-sec #export-csv").count()
        out["range_in_flow"] = page.locator("section[aria-labelledby='h-flow'] #range").count()
        page.locator("#g1").select_option("due_week")
        expect(page.locator("#pivot tbody tr td:first-child").first).to_contain_text("Week of")
        weeks = page.locator("#pivot tbody tr td:first-child").all_inner_texts()
        out["weeks"] = weeks
        page.locator("#g1").select_option("project")
        row = page.locator("#pivot tbody tr", has_text=WEB_API)
        expect(row).to_be_visible()
        out["ready_label"] = row.locator("a.pivot-n").first.get_attribute("aria-label")
        row.locator("a.pivot-n").first.click()
        page.wait_for_url("**/tasks?**")
        expect(page.locator("#cell-chip")).to_be_visible()
        out["chip"] = page.locator("#cell-chip").inner_text()
        expect(page.locator("#tabs [aria-selected='true']")).to_contain_text("Ready")
        out["titles"] = sorted(
            page.locator("#list .t-title, #list [data-id] .title").all_inner_texts()
        )
        out["rows"] = page.locator("#list .task").count()
        page.locator("[data-cell-clear]").click()
        expect(page.locator("#cell-chip")).to_be_hidden()
        out["url_after"] = page.url
        expect(page.locator("#tabs [data-tab='open']")).to_have_count(0)
        out["ready_tab_after"] = 0
        # The Ready tab can go before the list reloads; wait for the list itself to grow.
        page.wait_for_function("() => document.querySelectorAll('#list .task').length > 3")
        out["rows_after"] = page.locator("#list .task").count()
        browser.close()
    return out


async def test_insights_counts_open_the_same_tasks(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _drill(seeded))
    assert sorted(out["api_rows"]) == [DATA_API, WEB_API], out
    assert out["export_in_open"] == 1 and out["range_in_flow"] == 1, out
    dated = [w for w in out["weeks"] if w.startswith("Week of")]
    assert len(dated) >= 3 and out["weeks"][-1] == "No due date", out
    assert out["ready_label"] == f"3 ready, {WEB_API}", out
    assert WEB_API in out["chip"], out
    # The snoozed task is not counted in Insights, so the list it opens leaves it out too.
    assert out["rows"] == 3, out
    assert out["url_after"].endswith("/tasks") and out["ready_tab_after"] == 0, out
    assert out["rows_after"] > 3, out
