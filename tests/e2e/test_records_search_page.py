# ruff: noqa: F811
"""The global search page shows matching records beside tasks and notes."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from tests.e2e.test_records_ui import World, _browse, world  # noqa: F401

pytestmark = pytest.mark.e2e


def _search_page(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/search?q=Backend")
        page.wait_for_selector('[data-section="records"]')
        out["rows"] = page.locator('[data-section="records"] .row').all_inner_texts()
        out["href"] = page.locator('[data-section="records"] a').first.get_attribute("href")
        out["tab"] = page.locator('[data-search-in="records"]').inner_text()
        page.locator('[data-search-in="records"]').click()
        out["only_records"] = page.locator('[data-section="records"]').count()
        page.goto(f"{world.base_url}/search?q=zebra")
        page.wait_for_selector("#list .empty")
        out["none"] = page.locator('[data-section="records"]').count()
        out["none_tab"] = page.locator('[data-search-in="records"]').count()
        return out

    return _browse(world, go)


async def test_the_search_page_lists_matching_records_and_hides_the_group_when_empty(
    world: World,
) -> None:
    out = await asyncio.to_thread(_search_page, world)
    assert (
        len(out["rows"]) == 1 and "Backend Engineer" in out["rows"][0] and "Job" in out["rows"][0]
    )
    assert out["href"] == f"/record/{world.ids['job']}"
    assert out["tab"].startswith("Records") and out["only_records"] == 1
    assert out["none"] == 0 and out["none_tab"] == 0


def _counts(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/search?q=Filler")
        page.wait_for_selector('[data-section="records"]')
        out["sub"] = page.locator("#sub").inner_text()
        out["all"] = page.locator('[data-search-in="all"] .count').inner_text()
        out["chip"] = page.locator('[data-search-in="records"] .count').inner_text()
        out["heading"] = page.locator('[data-section="records"] h2 .meta').inner_text()
        out["first_page"] = page.locator('[data-section="records"] .row').count()
        page.locator("#more-records").click()
        page.wait_for_function(
            "document.querySelectorAll('[data-section=\"records\"] .row').length > 10"
        )
        out["after_more"] = page.locator('[data-section="records"] .row').count()
        return out

    return _browse(world, go)


async def test_search_counts_agree_with_the_records_they_list(world: World) -> None:
    out = await asyncio.to_thread(_counts, world)
    # 28 filler companies match and nothing else: every count says 28, not the 10 on the first page.
    assert out["sub"].startswith("28 results")
    assert out["all"] == out["chip"] == out["heading"] == "28"
    assert out["first_page"] == 10 and out["after_more"] == 20
