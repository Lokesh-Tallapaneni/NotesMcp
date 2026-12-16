# ruff: noqa: F811
"""C20: X completes the focused task on Tasks too; Shift X selects it, and the hints say so."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _focus(page: Any, title: str) -> Any:
    row = page.locator(".task[data-id]", has_text=title)
    expect(row).to_be_visible()
    box = row.bounding_box()
    assert box
    row.click(position={"x": box["width"] - 12, "y": box["height"] / 2})
    expect(row).to_have_attribute("aria-current", "true")
    return row


def _keys(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        out["hint"] = page.locator("#task-keys").inner_text()
        _focus(page, "Finish with X")
        page.keyboard.press("x")
        toast = page.locator(".toast.show", has_text="Finish with X")
        expect(toast).to_contain_text("Completed")
        out["selected_by_x"] = page.locator("#bulk").is_visible()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator(".task[data-id]", has_text="Finish with X")).to_have_count(1)
        _focus(page, "Pick with Shift X")
        page.keyboard.press("Shift+X")
        expect(page.locator("#bulk-n")).to_have_text("1 selected")
        page.keyboard.press("Shift+X")
        expect(page.locator("#bulk")).to_be_hidden()
        page.keyboard.press("?")
        out["keymap"] = page.locator("#keymap-table").inner_text()
        browser.close()
    return out


async def test_x_completes_on_tasks_and_shift_x_selects(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Finish with X", is_task=True)
    await seeded.svc.add_item(title="Pick with Shift X", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _keys(seeded))
    assert out["selected_by_x"] is False
    assert "Shift X select" in " ".join(out["hint"].split())
    assert "X done" in " ".join(out["hint"].split())
    assert "Complete the focused task\tToday, Inbox, Tasks, a project" in out["keymap"]
    assert "Shift X\tSelect for bulk actions\tTasks" in out["keymap"]
