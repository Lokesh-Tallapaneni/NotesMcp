# ruff: noqa: F811
"""The Tags page filter asks the server, so a tag past the first page is found (A-B16)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _filter(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for n in range(210):
            page.request.post(
                f"{seeded.base_url}/api/v1/tags", data={"name": f"filler-{n:03}"}, headers=HDR
            )
        page.request.post(
            f"{seeded.base_url}/api/v1/tags", data={"name": "zz-last-one"}, headers=HDR
        )
        page.goto(f"{seeded.base_url}/tags")
        expect(page.locator(".more-bar")).to_be_visible()
        out["first_page_has_it"] = page.locator("td", has_text="#zz-last-one").count()
        page.locator("#tag-filter").fill("zz-last")
        expect(page.locator("td", has_text="#zz-last-one")).to_be_visible()
        out["rows"] = page.locator("#list table.grid tbody tr").all_inner_texts()
        out["sub"] = page.locator("#sub").inner_text()
        page.locator("#tag-filter").fill("no-such-tag-at-all")
        expect(page.locator(".empty", has_text="No tags match")).to_be_visible()
        out["more_bar"] = page.locator(".more-bar").count()
        browser.close()
    return out


async def test_the_filter_finds_a_tag_beyond_the_first_page(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _filter(seeded))
    assert out["first_page_has_it"] == 0
    assert len(out["rows"]) == 1 and out["sub"].startswith("1 tag matches"), out
    assert out["more_bar"] == 0
