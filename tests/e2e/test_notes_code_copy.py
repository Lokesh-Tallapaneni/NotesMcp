# ruff: noqa: F811
"""A code block read in Notes has a Copy button, also after the body is redrawn in place."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
BODY = "- [ ] run it\n\n```\nuv run notesmcp --web\n```\n"


def _copy_buttons(seeded: Seeded, note_id: str) -> tuple[int, int]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={note_id}")
        expect(page.locator("#note-pane .body pre")).to_be_visible()
        opened = page.locator("#note-pane .md-copy").count()
        with page.expect_response(lambda r: "/view" in r.url and r.request.method == "GET"):
            page.locator("#note-pane .body input[type=checkbox]").click()
        expect(page.locator("#note-pane .body input[type=checkbox]")).to_be_checked()
        redrawn = page.locator("#note-pane .md-copy").count()
        browser.close()
    return opened, redrawn


async def test_notes_code_blocks_have_copy(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Run book", body=BODY, is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _copy_buttons(seeded, str(note.id)))
    assert out == (1, 1)
