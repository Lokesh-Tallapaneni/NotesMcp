# ruff: noqa: F811
"""C12: the Tasks key hints show until a row key is used; then a Keyboard shortcuts button."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _hints(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        hints = page.locator("#task-keys")
        button = page.get_by_role("button", name="Keyboard shortcuts")
        out["first_visit"] = (hints.is_visible(), button.is_visible())
        page.keyboard.press("j")
        expect(page.locator('.task[aria-current="true"]')).to_have_count(1)
        out["same_visit"] = (hints.is_visible(), button.is_visible())
        page.reload()
        page.locator("#list .task").first.wait_for()
        out["next_visit"] = (hints.is_visible(), button.is_visible())
        button.click()
        out["opens"] = page.locator("#keymap").is_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#keymap")).to_be_hidden()
        page.keyboard.press("?")
        out["question_mark"] = page.locator("#keymap").is_visible()
        browser.close()
    return out


async def test_key_hints_give_way_to_a_button_once_a_key_is_used(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _hints(seeded))
    assert out["first_visit"] == (True, False)
    assert out["same_visit"] == (True, False)
    assert out["next_visit"] == (False, True)
    assert out["opens"] is True
    assert out["question_mark"] is True


def _narrow(seeded: Seeded) -> tuple[bool, bool]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 760, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        out = (
            page.locator("#task-keys").is_visible(),
            page.get_by_role("button", name="Keyboard shortcuts").is_visible(),
        )
        browser.close()
    return out


async def test_a_narrow_window_gets_the_button_not_the_hint_row(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _narrow(seeded))
    assert out == (False, True)
