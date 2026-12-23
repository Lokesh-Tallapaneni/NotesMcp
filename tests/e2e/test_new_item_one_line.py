# ruff: noqa: F811
"""C10: New item is one line that reads dates and #tags; the rest sits under Add details."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}
# Ten days out: never Today, Tomorrow or Yesterday in any zone, so the label is always a weekday.
DUE = date.today() + timedelta(days=10)
# NM.dayOfKey's words (ds.js DAYS and MONTHS), which do not depend on the browser's locale.
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DUE_LABEL = f"{_DAYS[DUE.weekday()]} {DUE.day} {_MONTHS[DUE.month - 1]}"


def _visible(dlg: Any) -> list[str]:
    fields = {
        "Notes": dlg.get_by_label("Notes", exact=True),
        "Project": dlg.get_by_label("Project", exact=True),
        "Due": dlg.locator("[data-ni-due-pick]"),
    }
    return [name for name, field in fields.items() if field.is_visible()]


def _dialog(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        page.keyboard.press("c")
        dlg = page.locator("#new-item")
        expect(dlg).to_be_visible()
        title = dlg.get_by_role("textbox", name="Title")
        out["focused"] = title.evaluate("el => el === document.activeElement")
        out["shown"] = _visible(dlg)
        kind = dlg.get_by_role("radio", name="Task")
        out["kind_first"] = kind.bounding_box()["y"] < title.bounding_box()["y"]
        out["hint"] = title.get_attribute("placeholder")
        title.fill("Pay rent tomorrow #home")
        chips = dlg.locator("#ni-chips .chip")
        expect(chips).to_have_count(2)
        out["chips"] = chips.all_inner_texts()
        dlg.get_by_role("button", name="Add details").click()
        out["details"] = _visible(dlg)
        dlg.get_by_label("Notes", exact=True).fill("Landlord's account")
        due = dlg.get_by_role("button", name="Due No date")
        due.click()
        # The app's own date picker, styled like the rest of the page, not the browser's.
        picker = page.get_by_role("dialog", name="Due date")
        out["picker_in_dialog"] = picker.evaluate("el => !!el.closest('#new-item')")
        picker.get_by_label("Type a date").fill(DUE.isoformat())
        picker.locator("#dp-preview", has_text="in").wait_for()
        page.keyboard.press("Enter")
        expect(picker).to_be_hidden()
        out["due_shown"] = dlg.locator("[data-ni-due-pick]").inner_text()
        dlg.get_by_role("radio", name="Note").check()
        out["due_for_note"] = dlg.locator("[data-ni-due-pick]").is_visible()
        dlg.get_by_role("radio", name="Task").check()
        dlg.get_by_role("button", name="Create", exact=True).click()
        expect(dlg).to_be_hidden()
        found = page.request.get(
            f"{seeded.base_url}/api/v1/queries/find-items?limit=200", headers=HDR
        ).json()["items"]
        made = next(i for i in found if i["title"] == "Pay rent")
        out["made"] = {
            "is_task": made["is_task"],
            "body": made["body"],
            "due_day": (made["due_at"] or "")[:10],
            "tags": made["tag_names"],
        }
        browser.close()
    return out


async def test_new_item_is_one_line_with_details_behind_a_link(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialog(seeded))
    assert out["focused"] is True
    assert out["shown"] == []
    assert out["kind_first"] is True
    assert "#" in out["hint"]
    assert sorted(c.rsplit(" ", 1)[0] for c in out["chips"]) == ["Due Tomorrow", "Tag home"]
    assert out["details"] == ["Notes", "Project", "Due"]
    assert out["picker_in_dialog"] is True
    assert out["due_shown"] == DUE_LABEL
    assert out["due_for_note"] is False
    assert out["made"] == {
        "is_task": True,
        "body": "Landlord's account",
        "due_day": DUE.isoformat(),
        "tags": ["home"],
    }
