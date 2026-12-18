# ruff: noqa: F811
"""A link to an item that is gone marks no page as open, offers a search, and has one way back."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

HDR = {"X-Requested-With": "NotesMCP"}
GONE = "/item/01NOSUCHITEM000000000000"


def _gone(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/notes")
        page.evaluate(f"location.href = '{GONE}'")
        expect(page.get_by_role("heading", name="This item no longer exists")).to_be_visible()
        out["marked"] = page.locator("[aria-current]").count()
        page.get_by_role("link", name="Go back").click()
        page.wait_for_url(f"{base}/notes")
        page.goto(f"{base}{GONE}")
        out["direct"] = page.locator("#go-back").inner_text()
        page.get_by_role("searchbox", name="Search notes and tasks").fill("invoice")
        page.get_by_role("button", name="Search", exact=True).click()
        page.wait_for_url(f"{base}/search?q=invoice")

        # An item deleted for good while it is open shows the same choices.
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Short-lived"}, headers=HDR
        ).json()["id"]
        page.goto(f"{base}/notes")
        page.evaluate(f"location.href = '/item/{made}'")
        expect(page.locator("#title")).to_have_value("Short-lived")
        page.request.patch(f"{base}/api/v1/items/{made}", data={"archived": True}, headers=HDR)
        page.request.post(f"{base}/api/v1/archive/purge", data={"ids": [made]}, headers=HDR)
        page.evaluate("NM.live.refreshAll()")  # what a live change does
        expect(page.locator("#gone")).to_contain_text("This item no longer exists")
        out["after_delete"] = page.locator("#gone #go-back").inner_text()
        out["after_delete_search"] = page.locator("#gone input[name=q]").count()
        browser.close()
    return out


async def test_a_gone_item_offers_a_search_and_one_way_back(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _gone(seeded))
    assert out["marked"] == 0, out
    assert out["direct"] == "Go to Today", out
    assert out["after_delete"] == "Go back" and out["after_delete_search"] == 1, out
