# ruff: noqa: F811
"""Keyboard use of the Inbox: J moves to a row, Enter opens it, with no script error."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _enter_on_a_row(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{seeded.base_url}/inbox")
        page.wait_for_selector(".inbox-row")
        page.locator("body").press("j")
        page.wait_for_timeout(200)
        page.keyboard.press("Enter")
        page.wait_for_timeout(800)
        out = {"url": page.url, "errors": errors}
        browser.close()
    return out


async def test_enter_on_a_focused_inbox_row_opens_the_item(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Open me from the keyboard", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _enter_on_a_row(seeded))
    assert out["errors"] == [], out
    assert "/item/" in out["url"], out
