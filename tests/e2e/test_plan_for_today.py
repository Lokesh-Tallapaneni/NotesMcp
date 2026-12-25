# ruff: noqa: F811
"""E2 in a browser: plan a task from its page and see it on Today (design E02)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._item_props import show_property  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded, first: str, second: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{first}")
        show_property(page, "Plan for").select_option("today")
        # The toast names the item, as every toast does (the phone says the same words).
        expect(
            page.locator(".toast.show", has_text="Planned for today: Tidy the desk")
        ).to_be_visible()
        page.goto(f"{seeded.base_url}/item/{second}")
        show_property(page, "Plan for").select_option("evening")
        expect(page.locator(".toast.show", has_text="this evening")).to_be_visible()
        page.goto(f"{seeded.base_url}/today")
        expect(page.locator("#planned-sec")).to_be_visible()
        out["planned"] = page.locator("#planned").inner_text()
        out["evening"] = page.locator("#evening").inner_text()
        out["heads"] = [
            page.locator("#h-planned").inner_text().split("\n")[0],
            page.locator("#h-evening").inner_text().split("\n")[0],
        ]
        # take the first back off Today
        page.goto(f"{seeded.base_url}/item/{first}")
        expect(page.locator("#plan-sel")).to_have_value("today")
        page.locator("#plan-sel").select_option("none")
        expect(page.locator(".toast.show", has_text="Plan removed: Tidy the desk")).to_be_visible()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector("#capture-input")
        page.wait_for_timeout(500)
        out["after_clear_hidden"] = page.locator("#planned-sec").is_hidden()
        browser.close()
    return out


async def test_s01_plan_from_the_item_page_and_see_it_on_today(seeded: Seeded) -> None:
    one = await seeded.svc.add_item(title="Tidy the desk", is_task=True)
    two = await seeded.svc.add_item(title="Call mum", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _flow(seeded, str(one.id), str(two.id))
    )
    assert "Tidy the desk" in out["planned"] and "Call mum" not in out["planned"]
    assert "Call mum" in out["evening"]
    assert out["heads"] == ["Planned for today", "This evening"]
    assert out["after_clear_hidden"] is True
