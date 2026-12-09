# ruff: noqa: F811
"""Tidy up asks before it deletes an unused tag, and the toast names the tag (A-B17)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _tidy(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(f"{seeded.base_url}/api/v1/tags", data={"name": "lonely"}, headers=HDR)
        page.goto(f"{seeded.base_url}/tags")
        row = page.locator("aside .row", has_text="#lonely is not used")
        expect(row).to_be_visible()
        row.get_by_role("button", name="Delete").click()
        confirm = page.locator("aside [data-tagdel=lonely]")
        expect(confirm).to_be_visible()
        out["confirm"] = confirm.inner_text()
        names = page.request.get(f"{seeded.base_url}/api/v1/tags?q=lonely", headers=HDR).json()
        out["still_there"] = [t["name"] for t in names["items"]]
        confirm.click()
        expect(page.locator(".toast.show", has_text="#lonely")).to_be_visible()
        out["toast"] = page.locator(".toast.show").first.inner_text()
        names = page.request.get(f"{seeded.base_url}/api/v1/tags?q=lonely", headers=HDR).json()
        out["after"] = [t["name"] for t in names["items"]]
        browser.close()
    return out


async def test_tidy_up_confirms_before_deleting_an_unused_tag(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tidy(seeded))
    assert out["still_there"] == ["lonely"] and out["confirm"] == "Delete #lonely?", out
    assert out["toast"].startswith("Deleted tag: #lonely") and out["after"] == [], out
