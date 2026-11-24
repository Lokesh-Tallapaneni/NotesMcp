# ruff: noqa: E501, F811
"""Live changes in a real browser: "N new changes - Show" instead of a list that moves (design B04)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        mine = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        other = browser.new_context().new_page()
        mine.goto(f"{seeded.base_url}/tasks")
        mine.wait_for_selector(".task[data-id]")
        before = mine.locator(".task[data-id]").count()
        mine.wait_for_timeout(500)  # let the stream connect
        # somebody else changes data: a notice, and the list does not move by itself
        for title in ("Elsewhere one", "Elsewhere two"):
            other.request.post(
                f"{seeded.base_url}/api/v1/items",
                data={"title": title, "is_task": True},
                headers=HDR,
            )
        note = mine.locator("#live-note")
        expect(note).to_be_visible()
        expect(note).to_contain_text("2 new changes")
        out["rows_before_show"] = mine.locator(".task[data-id]").count() - before
        note.get_by_role("button", name="Show").click()
        expect(note).to_be_hidden()
        expect(mine.locator(".task", has_text="Elsewhere two")).to_be_visible()
        out["rows_after_show"] = mine.locator(".task[data-id]").count() - before
        # my own change is not news
        mine.evaluate("NM.api('/api/v1/items', { body: { title: 'Mine', is_task: true } })")
        mine.wait_for_timeout(900)
        out["own_note_hidden"] = mine.locator("#live-note").is_hidden()
        browser.close()
    return out


async def test_changes_from_elsewhere_announce_themselves_and_show_on_request(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["rows_before_show"] == 0 and out["rows_after_show"] == 2
    assert out["own_note_hidden"] is True
