# ruff: noqa: F811
"""Busy state, plain validation text, inline Saved and upload progress with Cancel (design B08)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._item_routes import ITEM_EDITS, only_edits  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        # M-23: a slow action shows the busy mark only after 300 ms
        stuck: list[Any] = []
        page.route(ITEM_EDITS, only_edits(lambda r: stuck.append(r)))
        complete = page.get_by_role("button", name="Complete")
        complete.click()
        out["busy_at_once"] = complete.get_attribute("aria-busy")
        page.wait_for_timeout(500)
        out["busy_later"] = complete.get_attribute("aria-busy")
        page.unroute(ITEM_EDITS)
        # M-21: a too-long body reads as a sentence with the limit
        page.get_by_role("button", name="Edit").first.click() if page.get_by_role(
            "button", name="Edit"
        ).count() else None
        browser.close()
    return out


async def test_b8_busy_mark_waits_300_ms(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Busy B8", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded, str(item.id)))
    assert out["busy_at_once"] is None and out["busy_later"] == "true"


def _long_body(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("#body-view.editable").focus()
        page.keyboard.press("Enter")
        # The body saves itself a second after typing; a body that is too long says so there.
        page.locator("#body-text").fill("x" * 300000)
        expect(page.locator("#err")).to_contain_text("too long")
        out["error"] = page.locator("#err").inner_text()
        page.locator("#body-text").fill("short and fine")
        expect(page.locator("#saved")).to_have_text("Saved")
        out["toasts"] = page.locator(".toast.show").count()
        browser.close()
    return out


async def test_b8_too_long_body_is_a_sentence_and_saving_says_saved_inline(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Long B8", body="hi", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _long_body(seeded, str(item.id)))
    assert "up to 256 KB" in out["error"] and "bytes (got" not in out["error"]
    assert out["toasts"] == 0


def _upload(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        held: list[Any] = []
        page.route(
            "**/api/v1/items/*/attachments",
            lambda r: held.append(r) if r.request.method == "POST" else r.continue_(),
        )
        page.set_input_files(
            "#att-file",
            files=[{"name": "slow.txt", "mimeType": "text/plain", "buffer": b"hello" * 1000}],
        )
        expect(page.locator("#att-progress")).to_be_visible()
        out["label"] = page.locator("#att-progress-label").inner_text()
        page.get_by_role("button", name="Cancel").click()
        expect(page.locator(".toast.show", has_text="cancelled")).to_be_visible()
        expect(page.locator("#att-progress")).to_be_hidden()
        page.unroute("**/api/v1/items/*/attachments")
        page.set_input_files(
            "#att-file", files=[{"name": "fine.txt", "mimeType": "text/plain", "buffer": b"hello"}]
        )
        expect(page.locator(".toast.show", has_text="Attached: fine.txt")).to_be_visible()
        expect(page.locator("#att-list")).to_contain_text("fine.txt")
        out["listed"] = page.locator("#att-list").inner_text()
        browser.close()
    return out


async def test_b8_upload_shows_progress_and_can_be_cancelled(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Upload B8", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _upload(seeded, str(item.id)))
    assert "Uploading slow.txt" in out["label"] and "fine.txt" in out["listed"]
