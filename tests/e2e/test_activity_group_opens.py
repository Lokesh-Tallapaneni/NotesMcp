# ruff: noqa: F811
"""A grouped Activity line ("You created 6 items") opens to every item, as on Android."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/activity")
        group = page.locator(".row", has_text="6 items")
        expect(group).to_be_visible()
        out["link_before"] = page.get_by_role("link", name="Item 6").count()
        show = group.get_by_role("button", name="Show all 6")
        out["expanded_before"] = show.get_attribute("aria-expanded")
        show.click()
        expect(page.get_by_role("link", name="Item 6")).to_be_visible()
        out["links"] = sorted(page.locator("[data-repeat-list] a").all_inner_texts())
        fewer = page.get_by_role("button", name="Show fewer")
        out["expanded_after"] = fewer.get_attribute("aria-expanded")
        out["href"] = page.get_by_role("link", name="Item 6").get_attribute("href")
        fewer.click()
        expect(page.get_by_role("link", name="Item 6")).to_have_count(0)
        out["back"] = group.get_by_role("button", name="Show all 6").count()
        browser.close()
    return out


async def test_a_grouped_change_opens_to_its_items_and_folds_again(seeded: Seeded) -> None:
    made = [await seeded.svc.add_item(title=f"Item {n}", is_task=True) for n in range(1, 7)]
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["link_before"] == 0 and out["expanded_before"] == "false"
    assert out["links"] == [f"Item {n}" for n in range(1, 7)]
    assert out["expanded_after"] == "true"
    assert out["href"] == f"/item/{made[5].id}"
    assert out["back"] == 1
