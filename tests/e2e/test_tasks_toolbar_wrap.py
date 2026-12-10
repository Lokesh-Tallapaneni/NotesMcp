# ruff: noqa: E501, F811
"""The Tasks toolbar wraps "Group by" together with its control (review LISTS-14)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _toolbar(seeded: Seeded, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 768}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        out: dict[str, Any] = page.evaluate(
            """() => {
              const label = [...document.querySelectorAll('.filter-bar span')].find((s) => s.textContent.trim() === 'Group by').getBoundingClientRect();
              const seg = document.getElementById('group').getBoundingClientRect();
              return {same_line: Math.abs((label.top + label.bottom) / 2 - (seg.top + seg.bottom) / 2) < 4, before: label.right <= seg.left};
            }"""
        )
        browser.close()
    return out


@pytest.mark.parametrize("width", [1024, 1100, 1440])
async def test_group_by_stays_beside_its_control_when_the_toolbar_wraps(
    seeded: Seeded, width: int
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _toolbar(seeded, width))
    assert out == {"same_line": True, "before": True}
