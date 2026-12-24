# ruff: noqa: F811
"""Review: every row has Keep and Revert, one primary Keep all, and each of them can be undone."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security.scope import Actor, acting_as  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        rows = page.locator("#list .row[data-change]")
        expect(rows).to_have_count(2)
        out["primary"] = page.locator("main .btn.primary").all_inner_texts()
        out["row_buttons"] = rows.first.locator("button").all_inner_texts()
        out["quiet"] = rows.first.locator("button.quiet").count()
        row = rows.filter(has_text="Pay rent on the 1st")
        row.get_by_role("button", name="Revert: Pay rent on the 1st").click()
        toast = page.locator(".toast.show", has_text="Reverted: Pay rent on the 1st")
        expect(toast).to_be_visible()
        expect(rows).to_have_count(1)
        toast.get_by_role("button", name="Undo").click()
        expect(rows).to_have_count(2)
        expect(page.locator("#list")).to_contain_text("Pay rent on the 1st")
        # A keeps the focused row, the next one takes focus, and Undo sends the change back.
        rows.first.focus()
        page.keyboard.press("a")
        expect(rows).to_have_count(1)
        expect(rows.first).to_be_focused()
        kept = page.locator(".toast.show", has_text="Kept:")
        kept.get_by_role("button", name="Undo").click()
        expect(rows).to_have_count(2)
        page.locator("#mark-all-read").click()
        expect(rows).to_have_count(0)
        page.locator(".toast.show", has_text="Kept 2 changes").get_by_role(
            "button", name="Undo"
        ).click()
        expect(rows).to_have_count(2)
        browser.close()
    return out


async def test_review_rows_keep_and_revert_and_each_can_be_undone(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Pay rent", is_task=True)
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await seeded.svc.update_item(item.id, title="Pay rent on the 1st")
        await seeded.svc.add_item(title="Call the landlord", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded, str(item.id)))
    assert out["primary"] == ["Keep 2 changes"], out
    assert out["row_buttons"] == ["Revert", "Keep"] and out["quiet"] == 1
    after = await seeded.svc.cache.get_item_row(str(item.id))
    assert after is not None and after["title"] == "Pay rent on the 1st"


def _phone_run(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{seeded.base_url}/review")
        head = page.locator("#list .group-head").first
        expect(head).to_be_visible()
        box = head.bounding_box()
        undo_run = head.get_by_role("button", name="Revert these 2").bounding_box()
        first_row = page.locator("#list .row[data-change]").first.bounding_box()
        browser.close()
    assert box and undo_run and first_row
    return {
        "head_bottom": box["y"] + box["height"],
        "button_bottom": undo_run["y"] + undo_run["height"],
        "row_top": first_row["y"],
    }


async def test_a_run_header_keeps_its_buttons_off_the_first_row_on_a_phone(seeded: Seeded) -> None:
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await seeded.svc.add_item(title="Book dentist", is_task=True)
        await seeded.svc.add_item(title="Call the landlord", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _phone_run(seeded))
    assert out["button_bottom"] <= out["head_bottom"] + 0.5 <= out["row_top"] + 1, out
