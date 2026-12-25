# ruff: noqa: F811
"""The Projects list: New, Rename, Move and Archive in one dialog, with Undo and the place kept."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _open(page: Any, seeded: Seeded) -> None:
    page.goto(f"{seeded.base_url}/projects")
    page.locator("#list tr[data-key]").first.wait_for()


def _row(page: Any, name: str) -> Any:
    return page.locator("#list tr", has=page.get_by_role("link", name=name, exact=True))


def _choose(page: Any, name: str, action: str) -> None:
    _row(page, name).get_by_role("button", name=f"Actions for {name}").click()
    page.get_by_role("menuitem", name=action).click()


def _focused(page: Any) -> str:
    return str(page.evaluate("() => document.activeElement.getAttribute('aria-label')"))


def _dialogs(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        _open(page, seeded)
        dialog = page.locator("#manage-dialog")
        asks: list[str] = []
        page.on("request", lambda r: asks.append(r.url) if "/api/" in r.url else None)
        _choose(page, "First", "Rename…")
        expect(dialog.get_by_label("Name")).to_be_focused()
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        out["after_escape"] = _focused(page)
        out["asks"] = list(asks)
        _choose(page, "First", "Archive…")
        out["question"] = page.locator("#pm-h").inner_text()
        expect(dialog.get_by_role("button", name="Cancel")).to_be_focused()
        dialog.get_by_role("button", name="Archive").click()
        toast = page.locator(".toast.show", has_text="Archived: First")
        expect(toast).to_be_visible()
        expect(_row(page, "First")).to_have_count(0)
        # The dialog leaves with a short exit; the row that took the place then has the focus.
        expect(page.get_by_role("button", name="Actions for Second")).to_be_focused()
        toast.get_by_role("button", name="Undo").click()
        expect(_row(page, "First")).to_have_count(1)
        browser.close()
    return out


async def test_escape_leaves_and_archive_can_be_undone_keeping_the_place(seeded: Seeded) -> None:
    first = await seeded.svc.create_project("First")
    await seeded.svc.create_project("Second")
    await seeded.svc.add_item(title="Open work", is_task=True, project_id=first.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialogs(seeded))
    assert out["asks"] == [], out  # opening and leaving a dialog asks the server nothing
    assert out["after_escape"] == "Actions for First"
    assert out["question"] == "Archive First with 1 open task?"


def _double(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        _open(page, seeded)
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
        page.get_by_role("button", name="New project", exact=True).click()
        page.locator("#manage-dialog").get_by_label("Name").fill("Twice")
        page.locator("#pm-go").dblclick()
        expect(page.locator(".toast.show", has_text="Created project: Twice")).to_be_visible()
        expect(_row(page, "Twice")).to_have_count(1)
        toasts = page.locator(".toast.show").count()
        # The dialog gives its focus back when its short exit ends.
        expect(page.locator("#manage-dialog")).to_be_hidden()
        _row(page, "Twice").get_by_role("button", name="Star Twice").focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("button", name="Unstar Twice")).to_be_visible()
        starred = _focused(page)
        browser.close()
    return {
        "creates": [u for u in sent if u.endswith("/projects")],
        "toasts": toasts,
        "starred": starred,
    }


async def test_a_double_click_makes_one_project_and_a_star_keeps_focus(seeded: Seeded) -> None:
    await seeded.svc.create_project("There")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _double(seeded))
    assert len(out["creates"]) == 1 and out["toasts"] == 1, out
    assert out["starred"] == "Unstar Twice"
