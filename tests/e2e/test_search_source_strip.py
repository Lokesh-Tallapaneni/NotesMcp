# ruff: noqa: F811
"""Search names its sources only when that says something: two or more, or one that is behind."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _strip(seeded: Seeded) -> dict[str, object]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_page()
        page.goto(f"{seeded.base_url}/search?q=spec")
        page.get_by_text("Write spec").first.wait_for()
        out = page.evaluate(
            """() => ({
              names: (NM.sourceNames || []).length,
              drawn: !!document.querySelector('[data-search-sources]'),
              strip: [...document.querySelectorAll('[data-search-sources] > span')]
                .map((e) => e.textContent.trim()),
            })"""
        )
        browser.close()
    return out


async def test_one_healthy_source_is_not_named_under_the_search(seeded: Seeded) -> None:
    seen = await asyncio.to_thread(_in_browser_thread, lambda: _strip(seeded))
    assert seen["names"] == 1
    assert seen["drawn"]
    assert seen["strip"] == []
