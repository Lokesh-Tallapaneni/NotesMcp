# ruff: noqa: E501, F811
"""N1: all tabs share one live connection, so a 7th tab no longer hangs behind the browser's 6-connection limit."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e

WRITE = "fetch('/api/v1/items', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'NotesMCP'}, body: JSON.stringify({title: 'Made elsewhere', is_task: true})})"


def _nine_tabs(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {"loaded": [], "stuck": []}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        for n in range(1, 10):
            page = ctx.new_page()
            try:
                page.goto(f"{seeded.base_url}/today", wait_until="load", timeout=8000)
                out["loaded"].append(n)
            except Exception:
                out["stuck"].append(n)
        browser.close()
    return out


async def test_n1_nine_tabs_all_load(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _nine_tabs(seeded))
    assert out == {"loaded": list(range(1, 10)), "stuck": []}


def _relay(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        tabs = [ctx.new_page() for _ in range(3)]
        for page in tabs:
            page.goto(f"{seeded.base_url}/tasks")
            page.locator("#filter").wait_for()
        tabs[0].wait_for_timeout(1500)  # the first tab has taken the lock and opened the stream
        tabs[0].evaluate(WRITE)
        for n, page in enumerate(tabs, start=1):
            expect(page.locator("#live-note")).to_be_visible(timeout=10000)
            out[f"tab{n}_note"] = page.locator("#live-note [data-live-text]").inner_text()
        # The tab that owns the connection leaves: another takes over and still hears changes.
        tabs[0].close()
        tabs[1].wait_for_timeout(1500)
        tabs[1].locator("#live-note [data-live-show]").click()
        expect(tabs[1].locator("#live-note")).to_be_hidden(timeout=10000)
        tabs[2].locator("#live-note [data-live-show]").click()
        tabs[1].evaluate(WRITE)
        expect(tabs[2].locator("#live-note")).to_be_visible(timeout=10000)
        out["after_handover_note"] = tabs[2].locator("#live-note [data-live-text]").inner_text()
        browser.close()
    return out


async def test_n1_a_change_reaches_every_tab_and_survives_the_connection_owner_leaving(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _relay(seeded))
    for key in ("tab1_note", "tab2_note", "tab3_note"):
        assert out[key] == "1 new change", out
    assert out["after_handover_note"] == "1 new change"
