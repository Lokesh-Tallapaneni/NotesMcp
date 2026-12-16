# ruff: noqa: F811
"""C4: an item shows only the properties it has; the rest wait under one Add property menu."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
UNSET_CONTROLS = ("#due-btn", "#plan-sel", "#repeat-sel", "#prio-sel", "#assignee-btn")


def _plain_task(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        add = page.get_by_role("button", name="Add property")
        expect(add).to_be_visible()
        out["controls"] = {c: page.locator(c).count() for c in UNSET_CONTROLS}
        out["meta"] = page.locator("#meta").inner_text()
        out["attachments_hidden"] = page.locator("#attachments").is_hidden()
        add.click()
        menu = page.get_by_role("menu", name="Add property")
        out["choices"] = menu.get_by_role("menuitem").all_inner_texts()
        menu.get_by_role("menuitem", name="Priority").click()
        prio = page.locator("#prio-sel")
        expect(prio).to_be_focused()
        prio.select_option("high")
        expect(page.locator(".toast.show", has_text="Priority")).to_be_visible()
        page.reload()
        expect(page.locator("#prio-sel")).to_have_value("high")
        page.set_input_files(
            "#att-file", files=[{"name": "plan.txt", "mimeType": "text/plain", "buffer": b"hi"}]
        )
        expect(page.locator("#attachments")).to_be_visible()
        expect(page.locator("#att-list")).to_contain_text("plan.txt")
        browser.close()
    return out


async def test_a_plain_task_shows_no_empty_controls_and_adds_one_from_the_menu(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="Plain task", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _plain_task(seeded, str(item.id)))
    assert out["controls"] == dict.fromkeys(UNSET_CONTROLS, 0)
    assert "Set date" not in out["meta"] and "Nobody" not in out["meta"]
    assert "None" not in out["meta"]
    assert out["attachments_hidden"]
    assert out["choices"][:4] == ["Due date", "Plan for", "Repeat", "Priority"]
    assert out["choices"][-1] == "File"


def _set_due(seeded: Seeded, item_id: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#due-btn")).to_be_visible()
        text = page.locator("#due-btn").inner_text()
        browser.close()
    return text


async def test_a_property_with_a_value_shows_without_the_menu(seeded: Seeded) -> None:
    from datetime import UTC, datetime, timedelta

    due = datetime.now(UTC) + timedelta(days=3)
    item = await seeded.svc.add_item(title="Dated task", is_task=True, due_at=due)
    text = await asyncio.to_thread(_in_browser_thread, lambda: _set_due(seeded, str(item.id)))
    assert text and text != "Set date"
