# ruff: noqa: F811
"""The Archive filter searches every archived item on the server, not just the loaded 200."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _archive(page: Any, base: str, ids: list[str]) -> None:
    r = page.request.post(
        f"{base}/api/v1/items/bulk", data={"action": "archive", "ids": ids}, headers=HDR
    )
    assert r.ok, r.text()


def _filter(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        # Archived first, so it sorts after the 205 fillers and is not on the first page.
        target = page.request.post(
            f"{base}/api/v1/items", data={"title": "Quarterly invoice"}, headers=HDR
        ).json()["id"]
        _archive(page, base, [target])
        fillers = [
            page.request.post(
                f"{base}/api/v1/items", data={"title": f"filler {n:03}"}, headers=HDR
            ).json()["id"]
            for n in range(205)
        ]
        _archive(page, base, fillers)
        page.goto(f"{base}/archive")
        expect(page.locator(".more-bar")).to_be_visible()
        out["first_page_has_it"] = page.locator("a.title", has_text="Quarterly invoice").count()
        page.locator("#filter").fill("quarterly")
        expect(page.locator("a.title", has_text="Quarterly invoice")).to_be_visible()
        out["rows"] = page.locator("#list table.grid tbody tr").count()
        out["sub"] = page.locator("#sub").inner_text()
        # Emptying the archive still names the whole archive, not the filtered rows.
        page.locator("#empty-archive").click()
        expect(page.locator("#purge-dialog")).to_be_visible()
        out["purge_heading"] = page.locator("#pg-h").inner_text()
        page.locator("#pg-cancel").click()
        expect(page.locator("#purge-dialog")).not_to_be_visible()
        page.locator("#filter").fill("no such words at all")
        expect(page.locator(".empty", has_text="No archived items match")).to_be_visible()
        out["empty"] = page.locator(".empty").inner_text()
        page.locator("#filter").fill("")
        expect(page.locator(".more-bar")).to_be_visible()
        out["sub_cleared"] = page.locator("#sub").inner_text()
        browser.close()
    return out


async def test_the_filter_finds_an_item_beyond_the_first_page(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _filter(seeded))
    assert out["first_page_has_it"] == 0, out
    assert out["rows"] == 1 and out["sub"] == "1 archived item matches “quarterly”", out
    # The exact number, counted on the server, so it can be typed to confirm.
    assert out["purge_heading"] == "Empty the archive: delete 206 items for good?", out
    assert out["empty"] == "No archived items match “no such words at all”", out
    assert out["sub_cleared"].endswith("+ archived"), out


def _only_synced(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        kept = page.request.post(
            f"{base}/api/v1/items", data={"title": "Synced card"}, headers=HDR
        ).json()["id"]
        _archive(page, base, [kept])

        # Stands in for an archive whose items all came from a source: none of them is local.
        def no_local(route: Any) -> None:
            if "source=local" in route.request.url:
                route.fulfill(json={"items": [], "total": 0, "next_cursor": None})
            else:
                route.continue_()

        page.route("**/queries/find-items*", no_local)
        page.goto(f"{base}/archive")
        expect(page.locator("a.title", has_text="Synced card")).to_be_visible()
        page.locator("#empty-archive").click()
        toast = page.locator(".toast", has_text="Nothing to delete")
        expect(toast).to_be_visible()
        out["toast"] = toast.first.inner_text()
        out["dialog_open"] = page.locator("#purge-dialog").is_visible()
        browser.close()
    return out


async def test_emptying_an_archive_of_synced_items_says_nothing_is_deleted(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _only_synced(seeded))
    assert not out["dialog_open"], out
    assert "synced items stay at their source" in out["toast"], out
