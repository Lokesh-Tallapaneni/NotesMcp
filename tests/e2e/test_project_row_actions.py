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


def _inline(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        row = page.locator("#list tr", has_text="Inline project")
        row.wait_for()
        asks: list[str] = []
        page.on("request", lambda r: asks.append(r.url) if "/api/" in r.url else None)
        row.locator("[data-edit]").click()
        name = page.get_by_role("textbox", name="Project name", exact=True)
        name.wait_for()
        focused = page.evaluate("() => document.activeElement.getAttribute('aria-label')")
        page.get_by_role("button", name="Cancel").click()
        back = page.evaluate("() => document.activeElement.textContent")
        page.locator("#list tr", has_text="Inline project").locator("[data-archive-ask]").click()
        keep = page.evaluate("() => document.activeElement.textContent")
        page.keyboard.press("Enter")
        page.locator('[data-show="archived"]').click()
        tab = page.evaluate("() => document.activeElement.dataset.show")
        page.wait_for_timeout(300)
        browser.close()
        return {"asks": asks, "focused": focused, "back": back, "keep": keep, "tab": tab}


async def test_opening_and_cancelling_a_row_action_asks_the_server_nothing(
    seeded: Seeded,
) -> None:
    await seeded.svc.create_project("Inline project")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _inline(seeded))
    # Rename puts the cursor in the name; Cancel goes back to the row; the Archive question
    # focuses Keep, the choice that changes nothing. None of it, nor Archived, refetches.
    assert out["asks"] == [], out
    assert (out["focused"], out["back"], out["keep"], out["tab"]) == (
        "Project name",
        "Rename",
        "Keep",
        "archived",
    ), out


def _archive_and_undo(seeded: Seeded, name: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        row = page.locator("#list tr", has_text=name)
        row.wait_for()
        row.locator("[data-archive-ask]").click()
        page.locator("#list [data-archive]").click()
        toast = page.locator(".toast.show", has_text=f"Archived: {name}")
        toast.wait_for()
        toast.get_by_role("button", name="Undo").click()
        page.locator("#list tr", has_text=name).wait_for()
        browser.close()
        return {"back": True}


async def test_archiving_from_the_list_offers_undo_as_the_project_page_does(
    seeded: Seeded,
) -> None:
    """The project page's Archive offered Undo; the Projects list's did not (S4-04)."""
    project = await seeded.svc.create_project("Undo me")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive_and_undo(seeded, "Undo me"))
    assert out["back"] is True
    row = await seeded.svc.cache.get_project_row(str(project.id))
    assert row is not None and not row["archived"]
