# ruff: noqa: F811
"""C16: a project's task circle completes the task with Undo, and X completes the focused row."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _complete(seeded: Seeded, pid: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/{pid}")
        circle = page.get_by_role("button", name="Complete: Click me")
        expect(circle).to_be_visible()
        circle.click()
        toast = page.locator(".toast", has_text="Completed: Click me")
        expect(toast).to_be_visible()
        expect(page.locator("#tasks .row", has_text="Click me")).to_have_count(0)
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#tasks .row", has_text="Click me")).to_have_count(1)
        page.locator("body").press("j")
        page.keyboard.press("j")
        focused = page.evaluate("document.activeElement.closest('.row').textContent")
        out["focused_key"] = "Key me" in focused
        page.keyboard.press("x")
        expect(page.locator(".toast", has_text="Completed: Key me")).to_be_visible()
        expect(page.locator("#tasks .row", has_text="Key me")).to_have_count(0)
        browser.close()
    return out


async def test_a_project_task_completes_from_its_circle_and_from_x(seeded: Seeded) -> None:
    project = await seeded.svc.create_project("Completing")
    await seeded.svc.add_item(title="Click me", is_task=True, project_id=project.id)
    await seeded.svc.add_item(title="Key me", is_task=True, project_id=project.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _complete(seeded, project.id))
    assert out == {"focused_key": True}
