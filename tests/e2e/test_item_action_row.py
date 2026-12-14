# ruff: noqa: F811
"""The item page's action row is as tall as its buttons, and titles keep their size."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

ROW = """() => { const row = document.getElementById('actions');
  const buttons = [...row.querySelectorAll('button')];
  return { row: row.getBoundingClientRect().height,
           tallest: Math.max(...buttons.map(b => b.getBoundingClientRect().height)),
           labels: buttons.map(b => b.textContent),
           title: parseFloat(getComputedStyle(document.getElementById('title')).fontSize) }; }"""


def _row(seeded: Seeded, item_id: str, phone: bool) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = (
            browser.new_context(
                viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
            )
            if phone
            else browser.new_context(viewport={"width": 1280, "height": 800})
        )
        page = context.new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("#actions button").first.wait_for()
        out: dict[str, Any] = page.evaluate(ROW)
        browser.close()
    return out


@pytest.mark.parametrize("phone", [False, True])
async def test_the_action_row_shows_its_buttons_whole(seeded: Seeded, phone: bool) -> None:
    item = await seeded.svc.add_item(title="Row check", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _row(seeded, str(item.id), phone))
    assert out["labels"][:3] == ["Complete", "Snooze", "Archive"], out
    assert out["row"] >= out["tallest"] >= 32, out
    # A title typed in place is larger than the 16 px touch floor for fields, and keeps its size.
    assert out["title"] >= 20, out


def _snooze_menu(seeded: Seeded, item_id: str, phone: bool) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = (
            browser.new_context(
                viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
            )
            if phone
            else browser.new_context(viewport={"width": 1280, "height": 800})
        )
        page = context.new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        snooze = page.locator('#actions [data-do="snooze"]')
        snooze.tap() if phone else snooze.click()
        menu = page.locator(".menu").last
        menu.wait_for()
        page.wait_for_timeout(300)
        button, box = snooze.bounding_box(), menu.bounding_box()
        assert button is not None and box is not None
        out = {
            "menu_top": box["y"],
            "menu_bottom": box["y"] + box["height"],
            "button_top": button["y"],
            "button_bottom": button["y"] + button["height"],
            "side": menu.get_attribute("data-side"),
        }
        browser.close()
    return out


async def test_the_snooze_menu_opens_above_the_bottom_bar(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Snooze from the bar", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _snooze_menu(seeded, str(item.id), True)
    )
    assert out["menu_bottom"] <= out["button_top"] and out["side"] == "top", out


async def test_the_snooze_menu_opens_below_the_button_at_the_top(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Snooze from the top", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _snooze_menu(seeded, str(item.id), False)
    )
    assert out["menu_top"] >= out["button_bottom"] and out["side"] == "bottom", out


def _toast_over_bar(seeded: Seeded, item_id: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
        ).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator('#actions [data-do="snooze"]').tap()
        page.locator("#snooze-menu button.menu-item").nth(1).tap()
        toast = page.locator(".toast").last
        toast.wait_for()
        page.wait_for_timeout(300)
        bar, box = page.locator("#actions").bounding_box(), toast.bounding_box()
        assert bar is not None and box is not None
        out = {"toast_bottom": box["y"] + box["height"], "bar_top": bar["y"]}
        browser.close()
    return out


async def test_a_toast_leaves_the_action_bar_uncovered(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Toast over the bar", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _toast_over_bar(seeded, str(item.id)))
    assert out["toast_bottom"] <= out["bar_top"], out
