"""An item's History says what each change did, in sentences (NM.diff)."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _history(seeded: Seeded, item_id: str) -> list[str]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#hist .hist").first).to_be_visible()
        out = page.locator("#hist .hist").all_inner_texts()
        browser.close()
    return out


async def test_history_names_a_rename_and_a_notes_edit(seeded: Seeded) -> None:  # noqa: F811
    item = await seeded.svc.add_item(title="Pay rent", is_task=True)
    await seeded.svc.update_item(item.id, title="Pay rent today")
    await seeded.svc.update_item(item.id, body="Landlord changed the account")
    lines = await asyncio.to_thread(_in_browser_thread, lambda: _history(seeded, str(item.id)))
    text = " | ".join(lines)
    assert "Renamed to “Pay rent today”" in text and "Edited the note" in text, text
