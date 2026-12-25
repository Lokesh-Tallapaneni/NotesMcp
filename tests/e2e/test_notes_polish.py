# ruff: noqa: E501, F811
"""E7 in a browser: notes look like notes, autosave, AI author chip, one owner name, Mentioned in (design E07)."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import pytest

from notesmcp.security.scope import Actor, acting_as

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _note_page(seeded: Seeded, note_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{note_id}")
        expect(page.locator("#title")).to_have_value("Launch checklist")
        meta = page.locator("#meta").inner_text()
        out["has_status"] = "Status" in meta
        out["has_due"] = "Due" in meta
        out["has_priority"] = page.locator("#prio-sel").count()
        out["circle"] = page.locator("#title-st svg").count()
        out["nav_notes"] = page.locator('.nav-link[href="/notes"]').get_attribute("aria-current")
        out["nav_tasks"] = page.locator('.nav-link[href="/tasks"]').get_attribute("aria-current")
        out["no_complete"] = page.get_by_role("button", name="Complete").count()
        page.get_by_role("button", name="Make it a task").click()
        expect(page.locator("#meta")).to_contain_text("Status")
        out["now_task"] = page.locator("#add-prop").count()
        out["tasks_current"] = page.locator('.nav-link[href="/tasks"]').get_attribute(
            "aria-current"
        )
        browser.close()
    return out


async def test_s01_a_note_does_not_look_like_a_task(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Launch checklist", body="steps", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _note_page(seeded, str(note.id)))
    assert not out["has_status"] and not out["has_due"] and out["has_priority"] == 0
    assert out["circle"] == 0 and out["no_complete"] == 0
    assert out["nav_notes"] == "page" and out["nav_tasks"] is None
    assert out["now_task"] == 1 and out["tasks_current"] == "page"


def _autosave(seeded: Seeded, note_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{note_id}")
        page.locator("#body-view.editable").focus()
        page.keyboard.press("Enter")
        page.locator("#body-text").fill("typed without pressing save")
        expect(page.locator("#saved")).to_have_text("Saved", timeout=6000)
        out["still_editing"] = page.locator("#body-edit").is_visible()
        out["stored"] = page.evaluate(
            f"fetch('/api/v1/items/{note_id}').then(r => r.json()).then(j => j.item.body)"
        )
        # a second edit goes through the fresh version (no conflict with itself)
        page.locator("#body-text").fill("second edit")
        page.locator("#title").focus()  # leaving the editor saves at once and finishes it
        expect(page.locator(".toast.show", has_text="Autosave me")).to_contain_text("Saved")
        expect(page.locator("#body-edit")).to_be_hidden()
        out["stored2"] = page.evaluate(
            f"fetch('/api/v1/items/{note_id}').then(r => r.json()).then(j => j.item.body)"
        )
        out["err"] = page.locator("#err").inner_text()
        browser.close()
    return out


async def test_s02_the_body_saves_itself(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Autosave me", body="old", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _autosave(seeded, str(note.id)))
    assert out["still_editing"] is True
    assert out["stored"] == "typed without pressing save" and out["stored2"] == "second edit"
    assert out["err"] == ""


def _authors(seeded: Seeded, ai_id: str, mine_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={ai_id}")
        expect(
            page.locator(".note-row", has_text="Summary of vendor call").locator(".author-chip")
        ).to_be_visible()
        out["ai_row_chip"] = (
            page.locator(".note-row", has_text="Summary of vendor call")
            .locator(".author-chip")
            .inner_text()
        )
        out["my_row_chip"] = (
            page.locator(".note-row", has_text="My own note").locator(".author-chip").count()
        )
        out["reader_chip"] = page.locator("#note-pane .author-chip").inner_text()
        out["preview"] = (
            page.locator(".note-row", has_text="Summary of vendor call")
            .locator(".clamp")
            .inner_text()
        )
        page.goto(f"{seeded.base_url}/item/{mine_id}")
        expect(page.locator("#hist .hist").first).to_be_visible()
        out["hist_names"] = [b.inner_text() for b in page.locator("#hist .hist b").all()]
        browser.close()
    return out


async def test_s03_ai_notes_are_marked_and_the_owner_is_always_you(seeded: Seeded) -> None:
    with acting_as(Actor(prefix="nmk_a", label="Claude Desktop", scope="write")):
        ai = await seeded.svc.add_item(
            title="Summary of vendor call",
            body="- [ ] Before launch\n- [x] Domain\nSee [[Draft pricing page]] .",
            is_task=False,
        )
    mine = await seeded.svc.add_item(title="My own note", body="plain", is_task=False)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _authors(seeded, str(ai.id), str(mine.id))
    )
    assert out["ai_row_chip"] == "AI · Claude Desktop" and out["my_row_chip"] == 0
    assert out["reader_chip"] == "AI · Claude Desktop"
    assert out["preview"] == "Before launch Domain See Draft pricing page."
    assert set(out["hist_names"]) == {"You"}


def _mention(seeded: Seeded, target_id: str, source_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{target_id}")
        expect(page.locator("#sg-ment")).to_be_visible()
        out["listed"] = page.locator("#mentioned").inner_text()
        page.get_by_role("button", name="Link").click()
        toast = page.locator(".toast.show", has_text="Linked in: Call notes")
        expect(toast).to_be_visible()
        expect(page.locator("#sg-ment")).to_be_hidden()
        out["linked_in"] = page.locator("#linked-in").inner_text()
        body = f"fetch('/api/v1/items/{source_id}').then(r => r.json()).then(j => j.item.body)"
        out["body"] = page.evaluate(body)
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#sg-ment")).to_be_visible()
        out["undone"] = page.evaluate(body)
        browser.close()
    return out


async def test_s04_mentioned_in_offers_a_one_click_link(seeded: Seeded) -> None:
    target = await seeded.svc.add_item(title="Draft pricing page", is_task=False)
    source = await seeded.svc.add_item(
        title="Call notes", body="Talked about the draft pricing page today.", is_task=False
    )
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _mention(seeded, str(target.id), str(source.id))
    )
    assert "Call notes" in out["listed"] and "Call notes" in out["linked_in"]
    assert out["body"] == "Talked about the [[draft pricing page]] today."
    assert out["undone"] == "Talked about the draft pricing page today."


def _item_editor(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("#body-view.editable").focus()
        page.keyboard.press("Enter")
        out["tools"] = [
            b.get_attribute("aria-label") for b in page.locator("#body-tools [data-insert]").all()
        ]
        page.locator("#body-text").fill("")
        page.get_by_role("button", name="Add a checkbox").click()
        out["checkbox"] = page.locator("#body-text").input_value()
        page.locator("#body-text").press_sequentially("see [[Draft pri")
        expect(page.get_by_role("listbox", name="Link to an item or note")).to_be_visible()
        page.keyboard.press("Enter")
        out["linked"] = page.locator("#body-text").input_value()
        expect(page.get_by_role("listbox", name="Link to an item or note")).to_have_count(0)
        browser.close()
    return out


async def test_s05_the_item_page_editor_has_the_notes_toolbar_and_link_picker(
    seeded: Seeded,
) -> None:
    await seeded.svc.add_item(title="Draft pricing page", is_task=False)
    note = await seeded.svc.add_item(title="Shared editor", body="x", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _item_editor(seeded, str(note.id)))
    assert out["tools"] == ["Link to an item or note", "Add a checkbox", "Add a tag", "Mention"]
    assert out["checkbox"] == "- [ ] "
    assert out["linked"].endswith("see [[Draft pricing page]]")


def _refresh_an_open_note(seeded: Seeded, note_id: str, change: Any) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        views: list[str] = []
        page.on("request", lambda r: views.append(r.url) if r.url.endswith("/view") else None)
        page.goto(f"{seeded.base_url}/notes?note={note_id}")
        page.locator("#note-pane .note-title").wait_for()
        opened = len(views)
        if change is not None:
            change()
        page.evaluate("NM.live.refreshAll()")
        page.wait_for_timeout(1200)
        browser.close()
    return {"opened": opened, "after": len(views)}


async def test_a_refresh_does_not_reopen_a_note_that_has_not_changed(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Steady note", is_task=False, body="Same text.\n")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _refresh_an_open_note(seeded, str(note.id), None)
    )
    assert out["after"] == out["opened"], out


async def test_a_refresh_reopens_a_note_that_changed_elsewhere(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Moving note", is_task=False, body="One.\n")
    loop = asyncio.get_running_loop()

    def edit_elsewhere() -> None:
        asyncio.run_coroutine_threadsafe(
            seeded.svc.update_item(note.id, body="Two.\n"), loop
        ).result(timeout=10)

    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _refresh_an_open_note(seeded, str(note.id), edit_elsewhere)
    )
    assert out["after"] > out["opened"], out


def _type_in_the_filter(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes")
        page.wait_for_selector(".note-row")
        page.evaluate(
            """() => {
              window.__redraws = 0; window.__lowered = 0;
              const reconcile = NM.reconcile;
              NM.reconcile = function (host) { if (host && host.id === 'note-list') window.__redraws += 1; return reconcile.apply(this, arguments); };
              const lower = String.prototype.toLowerCase;
              String.prototype.toLowerCase = function () { window.__lowered += 1; return lower.call(this); };
            }"""
        )
        page.locator("#filter").click()
        page.keyboard.type("alpha", delay=0)
        page.wait_for_timeout(700)
        out = page.evaluate(
            "() => ({ redraws: window.__redraws, lowered: window.__lowered, rows: document.querySelectorAll('.note-row').length })"
        )
        browser.close()
    return out


async def test_typing_in_the_notes_filter_redraws_once_and_does_not_re_read_every_note(
    seeded: Seeded,
) -> None:
    for n in range(80):
        await seeded.svc.add_item(title=f"alpha note {n}", is_task=False, body=f"body text {n}")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _type_in_the_filter(seeded))
    assert out["rows"] >= 40, out
    assert out["redraws"] <= 2, out  # one pass for the typed word, not one per key
    assert out["lowered"] <= 100 + 40, out  # each note's text is lowered once, not once per key


def _row_and_reader(seeded: Seeded, note_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={note_id}")
        row = page.locator(".note-row", has_text="Raft summary")
        expect(row).to_be_visible()
        out["preview"] = row.locator(".clamp").inner_text()
        expect(page.locator("#note-pane .note-bar")).to_be_visible()
        out["meta"] = page.locator("#note-pane .note-bar .meta").first.inner_text()
        browser.close()
    return out


async def test_a_body_that_opens_with_its_title_does_not_repeat_it_in_the_row(
    seeded: Seeded,
) -> None:
    note = await seeded.svc.add_item(
        title="Raft summary", body="# Raft summary\n\nLeaders win by majority vote.", is_task=False
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _row_and_reader(seeded, str(note.id)))
    assert out["preview"] == "Leaders win by majority vote.", out


async def test_the_reader_meta_with_one_source_does_not_start_with_a_separator(
    seeded: Seeded,
) -> None:
    note = await seeded.svc.add_item(title="Raft summary", body="text", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _row_and_reader(seeded, str(note.id)))
    # The note's id comes first, then when it was edited; never a bare separator.
    assert re.fullmatch(r"#\d+ · Edited .+", out["meta"]), out


def _missing_note(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note=01JZZZZZZZZZZZZZZZZZZZZZZZ")
        pane = page.locator("#note-pane")
        expect(pane.locator(".empty")).to_have_text("This note does not exist.")
        out = {
            "alert": pane.locator("[role=alert]").count(),
            "list": page.locator("[data-note]").count(),
        }
        browser.close()
    return out


async def test_a_link_to_a_missing_note_says_it_does_not_exist(seeded: Seeded) -> None:
    # Past the first page a missing note is still opened; it was a red "Could not open" alert.
    for n in range(205):
        await seeded.svc.add_item(title=f"Note {n}", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _missing_note(seeded))
    assert out["alert"] == 0 and out["list"] > 0, out


def _edit_button(seeded: Seeded, note_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={note_id}")
        out["heads"] = page.locator("#note-list .group-head").first.inner_text()
        pane = page.locator("#note-pane")
        pane.get_by_role("button", name="Edit", exact=True).click()
        page.locator("#note-body").fill("Changed with the button")
        pane.get_by_role("button", name="Done", exact=True).click()
        expect(page.locator(".toast.show", has_text="Saved: Button note")).to_be_visible()
        expect(pane.get_by_role("button", name="Edit", exact=True)).to_be_visible()
        out["body"] = pane.locator(".body").inner_text().strip()
        browser.close()
    return out


async def test_a_note_is_edited_with_a_visible_button(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Button note", body="first", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _edit_button(seeded, str(note.id)))
    assert out == {"heads": "Today", "body": "Changed with the button"}
