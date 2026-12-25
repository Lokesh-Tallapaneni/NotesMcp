# ruff: noqa: F811
"""A task row shows its id (#123) whether or not the Source column is drawn."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

VIEWPORTS = {"wide": {"width": 1280, "height": 900}, "phone": {"width": 390, "height": 844}}


def _row_ids(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for name, viewport in VIEWPORTS.items():
            page = browser.new_context(viewport=viewport).new_page()
            page.goto(f"{seeded.base_url}/tasks?tab=all")
            row = page.locator("#list .task", has_text="Write spec")
            expect(row).to_be_visible()
            ref = row.locator(".item-ref")
            out[name] = {"count": ref.count(), "visible": ref.count() == 1 and ref.is_visible()}
            out[name]["text"] = ref.inner_text() if ref.count() == 1 else ""
            page.close()
        browser.close()
    return out


async def test_a_task_row_shows_its_id_with_one_source_and_on_a_phone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _row_ids(seeded))
    for name in VIEWPORTS:
        assert out[name]["visible"] is True, (name, out)
        assert out[name]["text"].startswith("#"), (name, out)
