# ruff: noqa: E501, F811
"""Upcoming at 1024 and desktop: calendar chips and the "Next 14 days" titles keep a readable width (review LISTS-10)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

TITLE = "MOB-1054 Migrate p99 latency alerts to the new store"


def _measure(seeded: Seeded, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/upcoming")
        page.wait_for_selector(".cal-chip")
        page.wait_for_selector("#cal aside .row")
        out: dict[str, Any] = page.evaluate(
            """() => {
              const chip = document.querySelector('.cal-chip > span').getBoundingClientRect();
              const grid = document.querySelector('.cal-grid').getBoundingClientRect();
              const side = document.querySelector('#cal aside');
              const row = side.querySelector('.row');
              const title = row.querySelector('.title');
              return {
                chip_width: chip.width,
                side_below_grid: side.getBoundingClientRect().top >= grid.bottom,
                title_width: title.getBoundingClientRect().width,
                title_cut: title.scrollHeight > title.clientHeight + 1 || title.scrollWidth > title.clientWidth + 1,
                meta: row.querySelector('.meta').textContent.trim(),
                nums: row.querySelectorAll('.nums').length,
              };
            }"""
        )
        browser.close()
    return out


async def _seed(seeded: Seeded) -> None:
    await seeded.svc.add_item(
        title=TITLE, is_task=True, due_at=datetime.now(UTC) + timedelta(days=2)
    )


async def test_at_1024_the_next_14_days_sit_under_a_full_width_grid(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _measure(seeded, 1024))
    assert out["side_below_grid"] is True
    assert out["chip_width"] >= 55


async def test_at_desktop_a_next_14_days_title_uses_the_row_and_the_due_day_sits_under_it(
    seeded: Seeded,
) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _measure(seeded, 1440))
    assert out["side_below_grid"] is False
    assert out["title_width"] >= 200
    assert out["title_cut"] is False
    assert out["nums"] == 0 and out["meta"]
