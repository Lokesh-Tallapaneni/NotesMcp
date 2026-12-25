# ruff: noqa: F811
"""A double click on Remove or Delete never deletes for good (UX review STA-9)."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _double_click(page: Any, target: Any) -> None:
    """Two presses 150 ms apart at one spot; the second click has detail 2, as in a double click."""
    box = target.bounding_box()
    assert box is not None
    page.mouse.click(box["x"] + 8, box["y"] + box["height"] / 2)
    page.wait_for_timeout(150)
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    page.wait_for_timeout(400)


def _attachment(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(
            f"{seeded.base_url}/api/v1/items/{item_id}/attachments",
            data={"file_name": "notes.txt", "content_base64": base64.b64encode(b"hi").decode()},
            headers=HDR,
        )
        page.goto(f"{seeded.base_url}/item/{item_id}")
        remove = page.locator("[data-att-ask]")
        remove.wait_for()
        _double_click(page, remove)
        url = f"{seeded.base_url}/api/v1/items/{item_id}/attachments"
        out["left_after_double_click"] = len(page.request.get(url, headers=HDR).json()["items"])
        page.locator("[data-att-keep]").click()
        # From the keyboard, Enter on Remove lands on Keep, so a second Enter keeps the file.
        remove.focus()
        page.keyboard.press("Enter")
        out["focused"] = page.evaluate("document.activeElement.hasAttribute('data-att-keep')")
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        out["left_after_two_enters"] = len(page.request.get(url, headers=HDR).json()["items"])
        remove.click()
        page.locator("[data-att-del]").click()
        expect(page.locator(".toast.show", has_text="Removed: notes.txt")).to_be_visible()
        browser.close()
    return out


def _tag(seeded: Seeded) -> list[str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(f"{seeded.base_url}/api/v1/tags", data={"name": "lonely"}, headers=HDR)
        page.goto(f"{seeded.base_url}/tags")
        row = page.locator("aside .row", has_text="#lonely is not used")
        expect(row).to_be_visible()
        _double_click(page, row.get_by_role("button", name="Delete #lonely"))
        toast = page.locator(".toast.show", has_text="Deleted tag: #lonely")
        expect(toast).to_have_count(1)
        toast.get_by_role("button", name="Undo").click()
        expect(row).to_be_visible()
        names = page.request.get(f"{seeded.base_url}/api/v1/tags?q=lonely", headers=HDR).json()
        browser.close()
    return [t["name"] for t in names["items"]]


async def test_a_double_click_on_remove_keeps_the_attachment(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Has a file", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _attachment(seeded, str(item.id)))
    assert out["left_after_double_click"] == 1 and out["left_after_two_enters"] == 1, out
    assert out["focused"] is True, out


async def test_a_double_click_on_delete_deletes_a_tag_once_and_undo_restores_it(
    seeded: Seeded,
) -> None:
    assert await asyncio.to_thread(_in_browser_thread, lambda: _tag(seeded)) == ["lonely"]


def _tag_delete_fails(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(f"{seeded.base_url}/api/v1/tags", data={"name": "stuck"}, headers=HDR)
        page.route(
            "**/api/v1/tags/**",
            lambda route: (
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body='{"code":"database_busy","message":"busy","details":{}}',
                )
                if route.request.method == "DELETE"
                else route.fallback()
            ),
        )
        page.goto(f"{seeded.base_url}/tags")
        button = page.locator("aside .row", has_text="#stuck is not used").get_by_role(
            "button", name="Delete #stuck"
        )
        button.click()
        expect(page.locator(".toast.show", has_text="busy")).to_be_visible()
        enabled = button.is_enabled()
        browser.close()
    return {"enabled": enabled}


async def test_a_failed_tag_delete_leaves_the_button_usable(seeded: Seeded) -> None:
    """The button was disabled for the request and stayed disabled when it failed, so the delete
    could not be tried again without reloading (architecture review item 39)."""
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tag_delete_fails(seeded))
    assert out["enabled"] is True
