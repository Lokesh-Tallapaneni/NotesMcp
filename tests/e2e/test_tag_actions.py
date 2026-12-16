# ruff: noqa: F811
"""Each tag row has one actions menu, and Delete and Merge happen at once with an Undo."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _tag_names(page: Any, base: str, item_id: str) -> list[str]:
    item = page.request.get(f"{base}/api/v1/items/{item_id}", headers=HDR).json()
    return sorted(item["tag_names"])


def _flow(seeded: Seeded, ids: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/tags")
        rows = page.locator("#list tbody tr")
        perf = rows.filter(has=page.get_by_role("link", name="#perf", exact=True))
        expect(perf).to_have_count(1)
        out["buttons_in_a_row"] = perf.get_by_role("button").count()

        # Merge into: the palette picks the target; Undo splits them again.
        prf = rows.filter(has=page.get_by_role("link", name="#prf", exact=True))
        prf.get_by_role("button", name="Actions for #prf, used by 1 item").click()
        page.get_by_role("menuitem", name="Merge into…").click()
        expect(page.locator("#palette-input")).to_have_attribute(
            "placeholder", "Merge #prf into which tag?"
        )
        page.locator("#palette-input").fill("per")
        page.locator("#palette-list .pal-row", has_text="#perf").first.click()
        toast = page.locator(".toast.show", has_text="Merged #prf into #perf")
        expect(toast).to_be_visible()
        expect(prf).to_have_count(0)
        out["merged"] = _tag_names(page, base, ids["three"])
        toast.get_by_role("button", name="Undo").click()
        expect(prf).to_have_count(1)
        out["unmerged"] = _tag_names(page, base, ids["three"])

        # Delete: no confirm; the toast names the count and Undo puts it back.
        perf.get_by_role("button", name="Actions for #perf, used by 2 items").click()
        page.get_by_role("menuitem", name="Delete").click()
        toast = page.locator(".toast.show", has_text="Deleted tag: #perf from 2 items")
        expect(toast).to_be_visible()
        expect(perf).to_have_count(0)
        out["deleted"] = _tag_names(page, base, ids["one"])
        toast.get_by_role("button", name="Undo").click()
        expect(perf).to_have_count(1)
        out["restored"] = _tag_names(page, base, ids["one"])
        browser.close()
    return out


async def test_one_menu_per_tag_row_and_delete_and_merge_can_be_undone(seeded: Seeded) -> None:
    svc = seeded.svc
    one = await svc.add_item(title="One", tags=["perf"])
    await svc.add_item(title="Two", tags=["perf"])
    three = await svc.add_item(title="Three", tags=["prf"])
    out = await asyncio.to_thread(
        _in_browser_thread,
        lambda: _flow(seeded, {"one": str(one.id), "three": str(three.id)}),
    )
    assert out["buttons_in_a_row"] == 1
    assert out["merged"] == ["perf"] and out["unmerged"] == ["prf"]
    assert out["deleted"] == [] and out["restored"] == ["perf"]
