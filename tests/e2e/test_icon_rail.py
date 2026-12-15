# ruff: noqa: F811
"""C6: from 600 to 1199 px the sidebar is a 72 px icon rail, labelled on hover and focus."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

_BOX = (
    "(sel) => { const r = document.querySelector(sel).getBoundingClientRect();"
    " return [r.x, r.width]; }"
)


def _layout(seeded: Seeded, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list").wait_for()
        out["side"] = page.evaluate(_BOX, "#side")
        out["main"] = page.evaluate(_BOX, "#main")
        out["tabbar"] = page.locator(".tabbar").is_visible()
        inbox = page.locator("#side").get_by_role("link", name="Inbox")
        out["inbox_named"] = inbox.count()
        if width >= 600:
            inbox.hover()
            tip = page.locator("#rail-tip")
            out["tip_on_hover"] = tip.is_visible() and tip.inner_text()
            if out["tip_on_hover"]:
                out["tip_x"] = tip.bounding_box()["x"]
            page.locator("#side").get_by_role("link", name="Upcoming").focus()
            out["tip_on_focus"] = tip.is_visible() and tip.inner_text()
            dot = page.locator('#side .nav-link [data-count="unsorted"]')
            # The span is empty (no dot) until the counts arrive; only a filled one draws the dot.
            expect(dot).not_to_have_text("")
            out["count_box"] = dot.bounding_box()
        browser.close()
    return out


@pytest.mark.parametrize("width", [820, 1000])
async def test_a_tablet_or_small_laptop_gets_an_icon_rail(seeded: Seeded, width: int) -> None:
    await seeded.svc.add_item(title="Unsorted thought")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _layout(seeded, width))
    assert out["side"][1] == pytest.approx(72, abs=1)
    assert out["main"][0] == pytest.approx(72, abs=1)
    assert out["tabbar"] is False and out["inbox_named"] == 1
    assert out["tip_on_hover"] == "Inbox" and out["tip_x"] >= 72
    assert out["tip_on_focus"] == "Upcoming"
    box = out["count_box"]
    assert box is not None and 0 < box["width"] <= 8 and 0 < box["height"] <= 8


async def test_a_wide_window_keeps_the_full_sidebar_without_tips(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _layout(seeded, 1280))
    assert out["side"][1] == pytest.approx(248, abs=1)
    assert out["tip_on_hover"] is False and out["tip_on_focus"] is False


async def test_a_phone_keeps_the_tab_bar(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _layout(seeded, 599))
    assert out["tabbar"] is True
