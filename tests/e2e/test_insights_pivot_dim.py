# ruff: noqa: F811
"""Show more on Insights keeps each row's links for the grouping it was drawn with."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._waits import wait_for_held  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _more_while_regrouping(seeded: Seeded) -> list[str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/insights")
        page.locator("#g1").select_option("tag")
        expect(page.locator("#pivot-more")).to_be_visible()
        held: list[Any] = []
        page.route("**/summarize**", lambda route: held.append(route))
        page.locator("#g1").select_option("due_week")
        wait_for_held(page, held)
        page.locator("#pivot-more").click()
        hrefs = [str(a.get_attribute("href")) for a in page.locator("#pivot a.pivot-n").all()]
        held[0].abort()
        browser.close()
    return hrefs


async def test_show_more_keeps_the_rows_grouping_while_a_new_one_loads(seeded: Seeded) -> None:
    for n in range(8):
        await seeded.svc.add_item(title=f"Task {n}", is_task=True, tags=[f"area{n}"])
    hrefs = await asyncio.to_thread(_in_browser_thread, lambda: _more_while_regrouping(seeded))
    keys = {k for h in hrefs for k in parse_qs(urlsplit(h).query)}
    assert hrefs and "due_week" not in keys and "tag" in keys, hrefs
