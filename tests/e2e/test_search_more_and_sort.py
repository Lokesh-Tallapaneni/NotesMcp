# ruff: noqa: F811
"""C25: Search pages past 50 hits, sorts on the server, Top result only for Best match."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HITS = "#list a.title[href^='/item/']"


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/search?q=zebra")
        expect(page.locator(HITS)).to_have_count(50)
        out["top_best"] = page.get_by_text("Top result", exact=True).count()
        more = page.get_by_role("button", name="Show more", exact=True)
        out["shown_line"] = page.locator(".load-more", has=more).inner_text()
        more.click()
        expect(page.locator(HITS)).to_have_count(61)
        out["more_after"] = more.count()
        page.locator("#search-sort").select_option("updated")
        # The server sorts: the most recently edited hit is first, even though it ranks last.
        expect(page.locator(HITS).first).to_have_text("Zebra crossing late edit")
        out["top_sorted"] = page.get_by_text("Top result", exact=True).count()
        out["first_page"] = page.locator(HITS).count()
        out["sort_kept"] = page.locator("#search-sort").input_value()
        browser.close()
    return out


async def test_search_shows_more_and_sorts_on_the_server(seeded: Seeded) -> None:
    for n in range(60):
        await seeded.svc.add_item(
            title=f"zebra stripe {n:02d}", body="zebra zebra zebra", is_task=False
        )
    late = await seeded.svc.add_item(title="Zebra crossing late edit", body="", is_task=True)
    await seeded.svc.update_item(late.id, body="mentions a zebra once")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["top_best"] == 1, out
    assert "50 shown" in out["shown_line"], out
    assert out["more_after"] == 0
    assert out["top_sorted"] == 0 and out["first_page"] == 50 and out["sort_kept"] == "updated"
