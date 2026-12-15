# ruff: noqa: F811
"""C23: a note is edited as it reads; it saves as you type, Ctrl+S saves now, with Undo."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _stored(page: Any, item_id: str) -> str:
    return str(
        page.evaluate(
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json()).item.body",
            item_id,
        )
    ).strip()


def _flow(seeded: Seeded, first: str, second: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={first}")
        reading = page.locator("#note-pane article.doc")
        expect(reading).to_contain_text("Alpha")
        out["edit_button"] = page.get_by_role("button", name="Edit", exact=True).count()
        reading.get_by_text("Alpha").click()
        body = page.locator("#note-body")
        expect(body).to_be_focused()
        out["save_cancel"] = (
            page.get_by_role("button", name="Save", exact=True).count()
            + page.get_by_role("button", name="Cancel", exact=True).count()
        )
        body.press("End")
        body.type(" beta")
        expect(page.locator("#note-saved")).to_have_text("Saved")
        out["autosaved"] = _stored(page, first)
        body.type(" gamma")
        page.keyboard.press("Control+s")
        # Ctrl+S saves at once, well before the one-second autosave.
        expect(page.locator("#note-saved")).to_have_text("Saved", timeout=600)
        out["ctrl_s"] = _stored(page, first)
        body.press("Escape")
        expect(body).to_be_hidden()
        expect(reading).to_contain_text("Alpha beta gamma")
        toast = page.locator(".toast.show", has_text="Notes in place")
        expect(toast).to_contain_text("Saved")
        toast.get_by_role("button", name="Undo").click()
        expect(reading).not_to_contain_text("beta")
        out["after_undo"] = _stored(page, first)
        # Opening another note while typing keeps what was typed.
        reading.focus()
        page.keyboard.press("Enter")
        expect(body).to_be_focused()
        body.press("End")
        body.type(" kept")
        page.locator(f'[data-note="{second}"]').click()
        expect(page.locator("#note-pane .note-title")).to_have_text("Other note")
        page.wait_for_function(
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json())"
            ".item.body.trim() === 'Alpha kept'",
            arg=first,
        )
        out["kept"] = _stored(page, first)
        browser.close()
    return out


async def test_notes_edit_as_they_read_save_as_you_type_and_undo(seeded: Seeded) -> None:
    first = await seeded.svc.add_item(title="Notes in place", body="Alpha", is_task=False)
    second = await seeded.svc.add_item(title="Other note", body="Bravo", is_task=False)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _flow(seeded, str(first.id), str(second.id))
    )
    assert out["edit_button"] == 0 and out["save_cancel"] == 0
    assert out["autosaved"] == "Alpha beta"
    assert out["ctrl_s"] == "Alpha beta gamma"
    assert out["after_undo"] == "Alpha"
    assert out["kept"] == "Alpha kept"
