# ruff: noqa: E501, F811
"""Upcoming at 1024 and desktop: the calendar fills the page and its titles can be read (review LISTS-10)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

TITLE = "MOB-1054 Migrate p99 latency alerts to the new store"


def _measure(seeded: Seeded, width: int, view: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/upcoming?view={view}")
        page.wait_for_selector(".cal-chip")
        out: dict[str, Any] = page.evaluate(
            """() => {
              const text = document.querySelector('.cal-chip > span');
              const grid = document.querySelector('.cal-grid').getBoundingClientRect();
              const head = document.querySelector('.page-head').getBoundingClientRect();
              return {
                chip_width: text.getBoundingClientRect().width,
                fills_the_page: Math.abs(grid.width - head.width) < 2,
                cut: text.scrollHeight > text.clientHeight + 1,
              };
            }"""
        )
        browser.close()
    return out


async def _seed(seeded: Seeded) -> None:
    await seeded.svc.add_item(title=TITLE, is_task=True, due_at=datetime.now(UTC))


@pytest.mark.parametrize("width", [1024, 1440])
async def test_the_calendar_has_the_whole_width(seeded: Seeded, width: int) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _measure(seeded, width, "month"))
    assert out["fills_the_page"] is True and out["chip_width"] >= 55, out


async def test_a_week_shows_whole_titles(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _measure(seeded, 1280, "week"))
    assert out["cut"] is False, out
