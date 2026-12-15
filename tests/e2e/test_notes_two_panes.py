# ruff: noqa: F811
"""C11: from 840 px Notes shows its list and the open note side by side, like the rest."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _panes(seeded: Seeded, width: int) -> dict[str, bool]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/notes")
        row = page.locator(".note-row").first
        row.wait_for()
        row.click()
        expect(page.locator("#note-pane .note-title, #note-pane h1").first).to_be_visible()
        out = {
            "list": page.locator(".notes-side").is_visible(),
            "note": page.locator("#note-pane").is_visible(),
        }
        browser.close()
    return out


@pytest.mark.parametrize(("width", "both"), [(880, True), (839, False)])
async def test_notes_switches_to_one_pane_only_below_840(
    seeded: Seeded, width: int, both: bool
) -> None:
    await seeded.svc.add_item(title="A reading note", body="Some words", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _panes(seeded, width))
    assert out["note"] is True
    assert out["list"] is both
