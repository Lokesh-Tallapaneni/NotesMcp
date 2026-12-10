# ruff: noqa: E501, F811
"""On a phone the item actions take a fixed bar only when it holds a primary action (review NOTES-14)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _bars(seeded: Seeded, note_id: str, task_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        for name, item_id in (("note", note_id), ("task", task_id)):
            page.goto(f"{seeded.base_url}/item/{item_id}")
            archive = page.locator('#actions [data-do="archive"]')
            expect(archive).to_be_visible()
            out[name] = page.evaluate(
                "getComputedStyle(document.getElementById('actions')).position"
            )
        browser.close()
    return out


async def test_a_note_keeps_archive_in_the_top_bar_and_a_task_keeps_its_action_bar(
    seeded: Seeded,
) -> None:
    note = await seeded.svc.add_item(title="Platform handbook", body="text", is_task=False)
    task = await seeded.svc.add_item(title="Renew the certificate", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _bars(seeded, str(note.id), str(task.id))
    )
    assert out == {"note": "static", "task": "fixed"}
