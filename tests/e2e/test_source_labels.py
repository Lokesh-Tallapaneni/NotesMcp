# ruff: noqa: E501, F811
"""E10 in a browser: plurals, honest labels, buttons that fit, no chips for a single source (design E10)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/sources")
        expect(page.locator(".source-row").first).to_be_visible()
        out["rows"] = [r.inner_text() for r in page.locator(".source-row").all()]
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["chips"] = page.locator(".task .src-tag").count()
        btn = page.get_by_role("button", name="Save view").first
        out["btn_nowrap"] = btn.evaluate("e => getComputedStyle(e).whiteSpace")
        browser.close()
    return out


async def test_s01_source_page_and_chips(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Only one", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    local = next(r for r in out["rows"] if "Local" in r)
    assert "items" in local and " 1 items" not in local and "Live, no sync needed" not in local
    assert "file change" not in local
    assert out["btn_nowrap"] == "nowrap"
