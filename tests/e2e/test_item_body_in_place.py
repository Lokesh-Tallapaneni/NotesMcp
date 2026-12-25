# ruff: noqa: F811
"""C22: the item body is edited where it reads, saves as you type, and Undo takes it back."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _server_body(page: Any, item_id: str) -> str:
    return str(
        page.evaluate(
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json()).item.body",
            item_id,
        )
    ).strip()


def _flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        view = page.locator("#body-view")
        expect(view).to_contain_text("First line")
        out["buttons_before"] = page.get_by_role("button", name="Edit body").count()
        view.get_by_text("First line").click()
        box = page.locator("#body-text")
        expect(box).to_be_focused()
        out["save_cancel"] = (
            page.get_by_role("button", name="Save", exact=True).count()
            + page.get_by_role("button", name="Cancel", exact=True).count()
        )
        box.press("End")
        box.type(" and more")
        expect(page.locator("#saved")).to_have_text("Saved")
        out["saved_while_typing"] = _server_body(page, item_id)
        box.press("Escape")
        expect(box).to_be_hidden()
        expect(view).to_contain_text("First line and more")
        toast = page.locator(".toast.show", has_text="In place")
        expect(toast).to_contain_text("Saved")
        toast.get_by_role("button", name="Undo").click()
        expect(view).not_to_contain_text("and more")
        out["after_undo"] = _server_body(page, item_id)
        view.focus()
        page.keyboard.press("Enter")
        expect(box).to_be_focused()
        page.locator("#h-hist").click()
        expect(box).to_be_hidden()
        out["no_toast_without_change"] = page.locator(".toast.show", has_text="Saved").count()
        browser.close()
    return out


async def test_body_edits_in_place_saves_as_you_type_and_undo_takes_it_back(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="In place", body="First line", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded, str(item.id)))
    assert out["buttons_before"] == 0
    assert out["save_cancel"] == 0
    assert out["saved_while_typing"] == "First line and more"
    assert out["after_undo"] == "First line"
    assert out["no_toast_without_change"] == 0


def _restore_while_saving(seeded: Seeded, item_id: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        view = page.locator("#body-view")
        expect(view).to_contain_text("Original")
        view.get_by_text("Original").click()
        box = page.locator("#body-text")
        expect(box).to_be_focused()
        held: list[Any] = []

        def hold_first_save(route: Any) -> None:
            if route.request.method == "PATCH" and not held:
                held.append(route)
            else:
                route.continue_()

        page.route(f"**/api/v1/items/{item_id}", hold_first_save)
        box.press("End")
        box.type(" plus")  # its autosave is held at the server
        while not held:
            page.wait_for_timeout(50)
        box.fill("Original")  # back to what is stored, while that save waits
        page.wait_for_timeout(1500)  # the restore's own autosave comes due
        held[0].continue_()
        page.wait_for_timeout(2500)
        out = {"server": _server_body(page, item_id), "box": box.input_value()}
        browser.close()
        return out


async def test_putting_the_text_back_while_a_save_waits_is_saved_too(seeded: Seeded) -> None:
    """The restore read as unchanged (the stored body was still the original) and was dropped,
    so the server kept the edit the person had undone (CodeRabbit on #248)."""
    item = await seeded.svc.add_item(title="Restore me", body="Original")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _restore_while_saving(seeded, str(item.id))
    )
    assert (out["box"], out["server"]) == ("Original", "Original"), out
