# ruff: noqa: F811
"""A note's picture that cannot load becomes a link, attachments included (A-B9)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
BODY = "![shot](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12)\n\n![att](attachment:NOPE)"


def _pictures(seeded: Seeded, item_id: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        missing = page.locator(".md a.ext-image", has_text="Image: shot")
        expect(missing).to_be_visible()
        out = {
            "links": page.locator(".md .ext-image").all_inner_texts(),
            "images": page.locator(".md img").count(),
        }
        browser.close()
    return out


async def test_missing_and_malformed_attachment_pictures_read_as_links(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Pictures", body=BODY)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _pictures(seeded, str(item.id)))
    assert out == {"links": ["Image: shot", "Image: att"], "images": 0}, out


PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _missing_file(seeded: Seeded, item_id: str, folder: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{seeded.base_url}/api/v1/items/{item_id}/attachments",
            data={"file_name": "lost.png", "content_base64": base64.b64encode(PIXEL_PNG).decode()},
            headers={"X-Requested-With": "NotesMCP"},
        )
        (folder / made.json()["id"]).unlink()  # the stored file is gone; the record stays
        page.goto(f"{seeded.base_url}/item/{item_id}")
        thumb = page.get_by_role("button", name="Open lost.png")
        expect(thumb.locator(".att-kind")).to_be_visible()
        out["thumb_imgs"] = thumb.locator("img").count()
        thumb.click()
        expect(page.locator(".v-file")).to_contain_text("could not be loaded")
        out["viewer_imgs"] = page.locator("#v-img").count()
        browser.close()
    return out


async def test_an_attachment_whose_file_is_gone_shows_its_kind_not_a_broken_picture(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="Receipt", is_task=False)
    folder = seeded.svc.settings.attachments_path
    assert folder is not None
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _missing_file(seeded, str(item.id), folder)
    )
    assert out == {"thumb_imgs": 0, "viewer_imgs": 0}, out
