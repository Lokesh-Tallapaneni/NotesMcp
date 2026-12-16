# ruff: noqa: F811
"""C15: on wide screens a project row shows Rename, Move and Archive on hover and on focus."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

OPACITY = "e => getComputedStyle(e).opacity"


def _actions(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(
            viewport={"width": 1440, "height": 900}, reduced_motion="reduce"
        )
        page = context.new_page()
        page.goto(f"{seeded.base_url}/projects")
        row = page.locator("#list tr", has_text="Hover project")
        actions = row.locator(".row-actions")
        actions.wait_for(state="attached")
        out = {"resting": actions.evaluate(OPACITY)}
        row.locator("td").first.hover()
        out["hovered"] = actions.evaluate(OPACITY)
        page.mouse.move(0, 0)
        row.locator("[data-edit]").focus()
        out["focused"] = actions.evaluate(OPACITY)
        browser.close()
        return out


async def test_project_row_actions_show_on_hover_and_focus(seeded: Seeded) -> None:
    await seeded.svc.create_project("Hover project")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _actions(seeded))
    assert out == {"resting": "0", "hovered": "1", "focused": "1"}
