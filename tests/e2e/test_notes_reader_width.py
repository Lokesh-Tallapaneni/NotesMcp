# ruff: noqa: E501, F811
"""At 1024 the Notes reader keeps a readable measure; the list column gives way (review NOTES-15)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _widths(seeded: Seeded, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes")
        page.locator(".note-row", has_text="Platform handbook").click()
        expect(page.locator(".note-title")).to_have_text("Platform handbook")
        out: dict[str, Any] = page.evaluate(
            """() => ({
              list: document.querySelector('.notes-side').getBoundingClientRect().width,
              body: document.querySelector('#note-pane .doc .md, #note-pane .doc').getBoundingClientRect().width,
            })"""
        )
        browser.close()
    return out


async def test_the_reader_keeps_a_readable_measure_at_1024(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Platform handbook", body="On call. " * 80, is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _widths(seeded, 1024))
    assert out["body"] >= 400 and out["list"] >= 240


async def test_the_list_keeps_its_width_on_a_desktop(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Platform handbook", body="On call. " * 80, is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _widths(seeded, 1440))
    assert 340 <= out["list"] <= 460
