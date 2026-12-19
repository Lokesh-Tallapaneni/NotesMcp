# ruff: noqa: F811
"""C23: a note is edited as it reads; it saves as you type, Ctrl+S saves now, with Undo."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._waits import wait_for_fetched  # noqa: E402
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
        wait_for_fetched(
            page,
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


def _hold_first_save(page: Any, item_id: str) -> dict[str, Any]:
    """Hold this page's first autosave of the note (it carries the version it was based on)."""
    held: dict[str, Any] = {}

    def handler(route: Any) -> None:
        sent = route.request.post_data or ""
        if (
            route.request.method == "PATCH"
            and "expected_updated_at" in sent
            and "route" not in held
        ):
            held["route"] = route
        else:
            route.continue_()

    page.route(f"**/api/v1/items/{item_id}", handler)
    return held


def _typed_during_a_conflict(seeded: Seeded, note: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        held = _hold_first_save(page, note)
        page.goto(f"{seeded.base_url}/notes?note={note}")
        page.locator("#note-pane article.doc").get_by_text("Alpha").click()
        body = page.locator("#note-body")
        body.press("End")
        body.type(" B")
        page.wait_for_timeout(1500)  # the autosave of "Alpha B" is now held
        out["held"] = "route" in held
        page.evaluate(
            "(id) => fetch('/api/v1/items/' + id, {method: 'PATCH', headers: {'Content-Type':"
            " 'application/json', 'X-Requested-With': 'NotesMCP'}, body: JSON.stringify({body:"
            " 'Theirs'})})",
            note,
        )
        page.wait_for_timeout(300)
        body.type(" C")
        held["route"].continue_()
        expect(page.locator("#conflict")).to_be_visible()
        out["yours"] = page.locator("#conflict .conf-text").first.inner_text()
        page.get_by_role("button", name="Keep mine").click()
        expect(page.locator(".toast.show", has_text="Kept yours")).to_be_visible()
        out["stored"] = _stored(page, note)
        browser.close()
    return out


async def test_a_conflict_keeps_what_was_typed_after_the_failed_save(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Conflict note", body="Alpha", is_task=False)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _typed_during_a_conflict(seeded, str(note.id))
    )
    assert out["held"], out
    assert out["yours"].strip() == "Alpha B C", out
    assert out["stored"] == "Alpha B C", out


def _finish_lands_on_another_note(seeded: Seeded, first: str, second: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        held = _hold_first_save(page, first)
        page.goto(f"{seeded.base_url}/notes?note={first}")
        page.locator("#note-pane article.doc").get_by_text("Alpha").click()
        body = page.locator("#note-body")
        body.press("End")
        body.type(" x")
        page.locator(f'[data-note="{second}"]').click()  # finishes Alpha; its save is held
        reading = page.locator("#note-pane article.doc")
        expect(reading).to_contain_text("Bravo")
        out["held"] = "route" in held
        reading.get_by_text("Bravo").click()
        expect(body).to_be_visible()
        held["route"].continue_()
        toast = page.locator(".toast.show", has_text="Saved")
        expect(toast).to_be_visible()
        out["toast"] = toast.inner_text()
        out["b_still_editing"] = body.is_visible() and body.input_value() == "Bravo"
        toast.get_by_role("button", name="Undo").click()
        wait_for_fetched(
            page,
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json())"
            ".item.body.trim() === 'Alpha'",
            arg=first,
        )
        out["first"], out["second"] = _stored(page, first), _stored(page, second)
        browser.close()
    return out


async def test_finishing_a_note_leaves_the_next_notes_editor_alone(seeded: Seeded) -> None:
    first = await seeded.svc.add_item(title="First note", body="Alpha", is_task=False)
    second = await seeded.svc.add_item(title="Second note", body="Bravo", is_task=False)
    out = await asyncio.to_thread(
        _in_browser_thread,
        lambda: _finish_lands_on_another_note(seeded, str(first.id), str(second.id)),
    )
    assert out["held"], out
    assert "First note" in out["toast"], out
    assert out["b_still_editing"], out
    assert (out["first"], out["second"]) == ("Alpha", "Bravo"), out


# Count the page-wide mousedown listeners added after the page loaded.
COUNT_MOUSEDOWN = """(() => { window.__mousedowns = 0;
  const add = Document.prototype.addEventListener;
  Document.prototype.addEventListener = function (type, fn, opts) {
    if (type === 'mousedown') window.__mousedowns++;
    return add.call(this, type, fn, opts); }; })()"""


def _reopen(seeded: Seeded, first: str, second: str) -> int:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={first}")
        reading = page.locator("#note-pane article.doc")
        expect(reading).to_contain_text("Alpha")
        page.evaluate(COUNT_MOUSEDOWN)
        for note, text in ((first, "Alpha"), (second, "Bravo"), (first, "Alpha")):
            page.locator(f'[data-note="{note}"]').click()
            expect(reading).to_contain_text(text)
            reading.get_by_text(text).click()
            expect(page.locator("#note-body")).to_be_visible()
        added: int = page.evaluate("() => window.__mousedowns")
        browser.close()
    return added


async def test_opening_note_editors_adds_no_page_listeners(seeded: Seeded) -> None:
    first = await seeded.svc.add_item(title="First note", body="Alpha", is_task=False)
    second = await seeded.svc.add_item(title="Second note", body="Bravo", is_task=False)
    added = await asyncio.to_thread(
        _in_browser_thread, lambda: _reopen(seeded, str(first.id), str(second.id))
    )
    # Each editor used to add a document mousedown listener that held its old textarea forever.
    assert added == 0
