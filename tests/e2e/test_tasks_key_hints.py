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


def _hints(seeded: Seeded, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        hints = page.locator("#task-keys")
        out["shown"] = hints.is_visible()
        out["below"] = page.evaluate(
            "document.querySelector('#list').getBoundingClientRect().bottom <="
            " document.querySelector('#task-keys').getBoundingClientRect().top"
        )
        page.keyboard.press("j")
        page.reload()
        page.locator("#list .task").first.wait_for()
        out["still_shown"] = hints.is_visible()
        hints.get_by_role("button", name="All shortcuts").click()
        out["opens"] = page.locator("#keymap").is_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#keymap")).to_be_hidden()
        page.keyboard.press("?")
        out["question_mark"] = page.locator("#keymap").is_visible()
        browser.close()
    return out


async def test_the_keys_are_named_under_the_list_on_every_visit(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _hints(seeded, 1280))
    assert out == dict.fromkeys(("shown", "below", "still_shown", "opens", "question_mark"), True)


def _phone(seeded: Seeded) -> bool:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        shown = page.locator("#task-keys").is_visible()
        browser.close()
    return bool(shown)


async def test_a_phone_has_no_key_hints(seeded: Seeded) -> None:
    assert await asyncio.to_thread(_in_browser_thread, lambda: _phone(seeded)) is False
