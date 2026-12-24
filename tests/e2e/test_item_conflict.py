# ruff: noqa: F811
"""N7: an edit conflict on the item page never costs the typed text, and Keep mine then works."""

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


def _server_body(page: Any, item_id: str) -> str:
    return str(
        page.evaluate(
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json()).item.body",
            item_id,
        )
    )


def _two_tabs(seeded: Seeded, item_id: str) -> tuple[Any, Any, Any, Any]:
    pw = sync_api.sync_playwright().start()
    browser = _launch(pw)
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    a, b = ctx.new_page(), ctx.new_page()
    for page in (a, b):
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("#body-view.editable").wait_for()
    return pw, browser, a, b


def _edit(page: Any) -> None:
    page.locator("#body-view.editable").focus()
    page.keyboard.press("Enter")


def _conflict_flow(seeded: Seeded, item_id: str, choice: str = "Keep mine") -> dict[str, Any]:
    out: dict[str, Any] = {}
    pw, browser, a, b = _two_tabs(seeded, item_id)
    try:
        _edit(b)
        b.locator("#body-text").fill("TAB B TEXT")
        _edit(a)
        a.locator("#body-text").fill("tab A text")
        a.locator("#body-text").press("Escape")
        expect(a.locator("#body-edit")).to_be_hidden(timeout=10000)
        # B's autosave finds that A saved first.
        expect(b.locator("#conflict")).to_be_visible(timeout=10000)
        out["message"] = b.locator("#err").inner_text()
        out["theirs_shown"] = b.locator("#conflict-theirs").inner_text()
        out["text_kept"] = b.locator("#body-text").input_value()
        b.wait_for_timeout(2500)  # longer than the 1 s autosave
        out["server_after_wait"] = _server_body(b, item_id)
        b.get_by_role("button", name=choice).click()
        expect(b.locator("#body-edit")).to_be_hidden(timeout=10000)
        out["server_after_save"] = _server_body(b, item_id)
        out["panel_hidden_after"] = b.locator("#conflict").is_hidden()
        out["toast"] = b.locator(".toast.show").last.inner_text(timeout=5000)
    finally:
        browser.close()
        pw.stop()
    return out


async def test_n7_a_conflict_keeps_the_text_shows_theirs_and_keep_mine_then_replaces(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="Conflict probe", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _conflict_flow(seeded, str(item.id)))
    assert "Your text is still in the box" in out["message"]
    assert out["theirs_shown"].strip() == "tab A text"
    assert out["text_kept"] == "TAB B TEXT"
    assert out["server_after_wait"].strip() == "tab A text", "autosave must not overwrite theirs"
    assert out["server_after_save"].strip() == "TAB B TEXT"
    assert out["panel_hidden_after"] is True
    assert "Kept yours" in out["toast"]


def _reload_flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    pw, browser, a, b = _two_tabs(seeded, item_id)
    try:
        _edit(b)
        b.locator("#body-text").fill("TAB B DRAFT")
        _edit(a)
        a.locator("#body-text").fill("tab A text")
        a.locator("#body-text").press("Escape")
        expect(a.locator("#body-edit")).to_be_hidden(timeout=10000)
        b.reload()
        expect(b.locator("#body-edit")).to_be_visible(timeout=10000)
        expect(b.locator("#conflict")).to_be_visible(timeout=10000)
        out["draft_kept"] = b.locator("#body-text").input_value()
        out["theirs_shown"] = b.locator("#conflict-theirs").inner_text()
        b.get_by_role("button", name="Keep mine").click()
        expect(b.locator("#body-edit")).to_be_hidden(timeout=10000)
        out["server_after_save"] = _server_body(b, item_id)
    finally:
        browser.close()
        pw.stop()
    return out


async def test_n7_a_draft_restored_after_a_conflict_shows_theirs_and_saves(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="Conflict reload", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _reload_flow(seeded, str(item.id)))
    assert out["draft_kept"] == "TAB B DRAFT"
    assert out["theirs_shown"].strip() == "tab A text"
    assert out["server_after_save"].strip() == "TAB B DRAFT"


async def test_keep_both_on_the_item_page_joins_theirs_and_mine_as_notes_does(
    seeded: Seeded,
) -> None:
    """The item page offered only Keep mine and Keep theirs for the same note body Notes offers
    Keep both for (S4-01); one save engine now gives both pages the same three choices."""
    item = await seeded.svc.add_item(title="Conflict both", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _conflict_flow(seeded, str(item.id), "Keep both")
    )
    assert out["server_after_save"].strip() == "tab A text\n\n---\n\nTAB B TEXT"
    assert out["panel_hidden_after"] is True
    assert "Kept both versions" in out["toast"]
