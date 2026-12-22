# ruff: noqa: F811
"""Search Show more keeps focus on the new hit; an older page never draws over a newer query."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HITS = "#list a.title[href^='/item/']"
FOCUSED = "() => document.activeElement && document.activeElement.getAttribute('href')"


def _is_status_read(url: str) -> bool:
    """The statuses read of the rows shown, by ids."""
    return "/queries/find-items" in url and "with_status=true" in url and "ids=" in url


def _wait_for(page: Any, held: list[Any], n: int) -> None:
    while len(held) < n:
        page.wait_for_timeout(50)


def _focus_through_statuses(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/search?q=zebra")
        expect(page.locator(HITS)).to_have_count(50)
        page.wait_for_load_state("networkidle")
        held: list[Any] = []
        page.route(_is_status_read, lambda route: held.append(route))
        page.get_by_role("button", name="Show more", exact=True).focus()
        page.keyboard.press("Enter")
        expect(page.locator(HITS)).to_have_count(60)
        landed = page.evaluate(FOCUSED)
        _wait_for(page, held, 1)
        with page.expect_response(lambda r: _is_status_read(r.url)):
            held[0].continue_()
        page.wait_for_timeout(200)
        out = {"landed": landed, "after": page.evaluate(FOCUSED)}
        browser.close()
    return out


async def test_focus_stays_on_the_first_new_hit_when_statuses_arrive(seeded: Seeded) -> None:
    for n in range(60):
        await seeded.svc.add_item(title=f"zebra task {n:02d}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _focus_through_statuses(seeded))
    assert out["landed"] and out["landed"].startswith("/item/"), out
    assert out["after"] == out["landed"], out


def _stale_page(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/search?q=zebra")
        expect(page.locator(HITS)).to_have_count(50)
        held: list[Any] = []
        page.route("**/queries/search**", lambda route: held.append(route))
        page.get_by_role("button", name="Show more", exact=True).click()
        _wait_for(page, held, 1)
        page.fill("#q", "giraffe")
        page.keyboard.press("Enter")
        _wait_for(page, held, 2)
        held[0].continue_()
        page.wait_for_timeout(300)
        out = {"during_b": page.locator(HITS).count()}
        held[1].continue_()
        expect(page.locator(HITS)).to_have_count(1)
        browser.close()
    return out


async def test_a_page_of_an_older_query_never_draws_over_a_newer_one(seeded: Seeded) -> None:
    for n in range(60):
        await seeded.svc.add_item(title=f"zebra note {n:02d}", is_task=False)
    await seeded.svc.add_item(title="giraffe note", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _stale_page(seeded))
    assert out["during_b"] == 0, out
