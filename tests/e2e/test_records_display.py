# ruff: noqa: F811
"""C32: Filter stands alone; layout, sort, column order and views sit in one Display menu."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import unquote

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_records_ui import World, _browse, world  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _headers(page: Any) -> list[str]:
    cells = page.locator("#records-body thead th:not(.sel-col)").all_inner_texts()
    return ["".join(c.split()).rstrip("↑↓") for c in cells]


def _display(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Company")
        expect(page.locator("#records-body tbody tr")).to_have_count(25)
        out["toolbar"] = page.locator("#rec-tools button").all_inner_texts()
        page.get_by_role("button", name="Display").click()
        menu = page.get_by_role("dialog", name="Display")
        expect(menu).to_be_visible()
        out["sections"] = menu.locator(".menu-head").all_inner_texts()
        menu.get_by_role("checkbox", name="Website").check()
        expect(page.locator("#records-body thead th:not(.sel-col)")).to_have_count(2)
        menu.get_by_role("button", name="Move Website up").click()
        expect(page.locator("#records-body thead th:not(.sel-col)").first).to_contain_text(
            "Website"
        )
        out["after_up"] = _headers(page)
        out["focus_kept"] = page.evaluate("document.activeElement.getAttribute('aria-label')")
        menu.locator('li[data-col="name"]').drag_to(menu.locator('li[data-col="website"]'))
        expect(page.locator("#records-body thead th:not(.sel-col)").first).to_contain_text("Name")
        out["after_drag"] = _headers(page)
        menu.get_by_label("Sort by").select_option(label="Name ↓")
        expect(page.locator('th[aria-sort="descending"]')).to_have_count(1)
        out["url"] = unquote(page.url.split("?", 1)[1])
        menu.get_by_role("button", name="Save current view…").click()
        page.locator("#vd-name").fill("Mine")
        page.locator("#vd-save").click()
        expect(page.locator("#rec-views [data-view-id]")).to_have_count(1)
        out["tab_has_x"] = page.locator("#rec-views [data-view-del]").count()
        page.get_by_role("button", name="Display").click()
        delete = page.get_by_role("dialog", name="Display").get_by_role(
            "button", name="Delete view Mine"
        )
        expect(delete).to_be_visible()
        delete.click()
        expect(page.locator(".toast.show", has_text="Removed view: Mine")).to_be_visible()
        # Both permanent deletes are red.
        page.keyboard.press("Escape")
        page.locator("#records-body tbody tr [data-pick]").first.check()
        out["bulk_open"] = page.locator('[data-rbulk="delete"]').get_attribute("class")
        page.locator('[data-rbulk="delete"]').click()
        out["bulk_delete"] = page.locator("#bulk-delete-go").get_attribute("class")
        page.keyboard.press("Escape")
        page.goto(f"{world.base_url}/record/{world.ids['stripe']}")
        out["open"] = page.locator("#rec-delete").get_attribute("class")
        page.locator("#rec-delete").click()
        out["delete"] = page.locator("#delete-go").get_attribute("class")
        # The page leaves for the table at once; the table says what was deleted.
        page.locator("#delete-go").click()
        page.wait_for_url("**/records**")
        expect(page.locator(".toast.show", has_text="Deleted: Stripe")).to_be_visible()
        page.reload()
        page.locator("#records-body").wait_for()
        out["toast_after_reload"] = page.locator(".toast.show", has_text="Deleted").count()
        return out

    return _browse(world, go)


async def test_one_display_menu_holds_sort_columns_and_views(world: World) -> None:
    out = await asyncio.to_thread(_display, world)
    assert out["toolbar"] == ["Filter", "Display"], out
    assert out["sections"] == ["Sort", "Columns"], out
    assert out["after_up"] == ["Website", "Name"], out
    assert out["focus_kept"] == "Move Website up", out
    assert out["after_drag"] == ["Name", "Website"], out
    assert "cols=name,website" in out["url"] and "sort=name:desc" in out["url"], out
    assert out["tab_has_x"] == 0, out
    assert "danger" in out["bulk_delete"] and "primary" not in out["bulk_delete"], out
    assert "danger" in out["delete"] and "primary" not in out["delete"], out
    assert "danger" in out["bulk_open"] and "danger" in out["open"], out
    assert out["toast_after_reload"] == 0, out
