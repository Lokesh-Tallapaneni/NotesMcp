# ruff: noqa: E501, F811
"""The Complete control on an overdue row is the same circle as on any row; the due text says overdue (review LISTS-13)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

TITLE = "Renew the TLS certificate"


def _glyphs(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        for path, row in (("/today", ".row"), ("/tasks", ".task")):
            page.goto(f"{seeded.base_url}{path}")
            target = page.locator(row, has_text=TITLE).first
            target.wait_for()
            out[path] = {
                "glyph": target.locator(".status-btn svg").get_attribute("class"),
                "due_over": target.locator(".due-over").count(),
            }
        browser.close()
    return out


async def test_an_overdue_row_completes_from_a_plain_circle(seeded: Seeded) -> None:
    await seeded.svc.add_item(
        title=TITLE, is_task=True, due_at=datetime.now(UTC) - timedelta(days=3)
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _glyphs(seeded))
    for path in ("/today", "/tasks"):
        assert out[path]["glyph"] == "st st-open", path
        assert out[path]["due_over"] >= 1, path
