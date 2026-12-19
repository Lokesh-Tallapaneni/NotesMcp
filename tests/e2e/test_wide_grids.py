# ruff: noqa: F811
"""Insights' charts and the Tags page keep their own columns while wide and stack below 1200 px."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
PROBE = """cls => {
  const el = document.createElement('div');
  el.className = 'cols ' + cls;
  el.style.width = '1000px';
  el.innerHTML = '<div></div><aside></aside>';
  document.body.appendChild(el);
  const cols = getComputedStyle(el).gridTemplateColumns;
  el.remove();
  return cols;
}"""


def _columns(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for width in (1280, 1000):
            page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
            page.goto(f"{seeded.base_url}/today")
            for name, cls in (("insights", "insights-cols"), ("tags", "tags-cols")):
                out[f"{name}@{width}"] = page.evaluate(PROBE, cls)
            page.close()
        browser.close()
    return out


async def test_page_grids_keep_their_columns_while_wide(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _columns(seeded))
    # 1000 px wide with a 40 px gap: two equal halves, and the Tidy up column at 280 px.
    assert out["insights@1280"] == "480px 480px", out
    assert out["tags@1280"].endswith(" 280px"), out
    assert out["insights@1000"] == out["tags@1000"] == "1000px", out
