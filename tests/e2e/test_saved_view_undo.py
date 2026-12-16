# ruff: noqa: F811
"""Removing a saved view names it in the toast and Undo brings it back (B-B17)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _views(page: Any, base: str) -> list[dict[str, Any]]:
    answer = page.request.get(f"{base}/api/v1/saved-views?scope=tasks", headers=HDR).json()
    items: list[dict[str, Any]] = answer["items"]
    return items


def _remove_and_undo(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        state = {"tab": "overdue", "group": "none"}
        page.request.post(
            f"{base}/api/v1/saved-views",
            data={"scope": "tasks", "name": "Late work", "state": state},
            headers=HDR,
        )
        page.goto(f"{base}/tasks")
        tab = page.locator("[data-view]", has_text="Late work")
        expect(tab).to_be_visible()
        tab.click()  # the view in use is the one removed
        expect(tab).to_have_attribute("aria-selected", "true")
        page.locator("[data-view-del]").first.click()
        toast = page.locator(".toast.show", has_text="Late work")
        expect(toast).to_be_visible()
        out["toast"] = toast.inner_text()
        out["gone"] = _views(page, base)
        toast.get_by_role("button", name="Undo").click()
        back = page.locator("[data-view]", has_text="Late work")
        expect(back).to_be_visible()
        out["selected"] = back.get_attribute("aria-selected")
        out["back"] = [(v["name"], v["state"]) for v in _views(page, base)]
        browser.close()
    return out


async def test_a_removed_view_is_named_and_can_be_undone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _remove_and_undo(seeded))
    assert out["toast"].startswith("Removed view: Late work") and out["gone"] == [], out
    assert out["back"] == [("Late work", {"tab": "overdue", "group": "none"})], out
    # Undo puts you back on the view you were using.
    assert out["selected"] == "true", out


def _rename(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        state = {"tab": "overdue", "group": "none"}
        page.request.post(
            f"{base}/api/v1/saved-views",
            data={"scope": "tasks", "name": "Late work", "state": state},
            headers=HDR,
        )
        page.goto(f"{base}/tasks")
        tab = page.locator("[data-view]", has_text="Late work")
        tab.focus()
        page.keyboard.press("F2")
        dialog = page.locator("#view-dialog")
        expect(dialog.get_by_role("heading", name="Rename view")).to_be_visible()
        out["prefilled"] = page.locator("#vd-name").input_value()
        page.locator("#vd-name").fill("Overdue at work")
        dialog.get_by_role("button", name="Rename").click()
        toast = page.locator(".toast.show", has_text="Renamed view: Overdue at work")
        expect(toast).to_be_visible()
        expect(page.locator("[data-view]", has_text="Overdue at work")).to_be_visible()
        out["after"] = [(v["name"], v["state"]) for v in _views(page, base)]
        browser.close()
    return out


async def test_f2_renames_a_view_and_keeps_its_choices(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _rename(seeded))
    assert out["prefilled"] == "Late work", out
    assert out["after"] == [("Overdue at work", {"tab": "overdue", "group": "none"})], out
