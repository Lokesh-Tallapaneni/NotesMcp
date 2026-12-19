# ruff: noqa: F811
"""Activity's Who tab and action list ask the server, so an older agent change is found at once."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _filters(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/activity")
        expect(page.locator("#list .row").first).to_be_visible()
        out["ops_offered"] = page.locator("#act-op option").count()
        page.get_by_role("tab", name="Agents").click()
        expect(page.locator("#list .row", has_text="Agent's item")).to_have_count(1)
        out["agent_rows"] = page.locator("#list .row").count()
        page.get_by_role("tab", name="Everyone").click()
        page.locator("#act-op").select_option("set_due")
        expect(page.locator("#list .row")).to_have_count(1)
        page.locator("#act-op").select_option("archive_item")
        expect(page.locator("#list .empty")).to_contain_text("in the last 30 days")
        browser.close()
    return out


async def test_the_agents_tab_finds_an_agent_change_older_than_the_first_page(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="Agent's item")
    await seeded.svc.cache.record_item_change(
        item_id=str(item.id),
        op="set_due",
        actor_prefix="k",
        actor_label="agent",
        request_id=None,
        by_agent=True,
        diff={"due_at": [None, "2026-12-30T00:00:00+00:00"]},
    )
    for n in range(60):
        await seeded.svc.update_item(item.id, title=f"Agent's item {n}")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _filters(seeded))
    # Found without pressing Load earlier, though 60 newer edits come first.
    assert out["agent_rows"] >= 1, out
    assert out["ops_offered"] > 10, out
