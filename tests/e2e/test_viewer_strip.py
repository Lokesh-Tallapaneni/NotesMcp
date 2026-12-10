# ruff: noqa: E501, F811
"""The attachment viewer's strip shows pictures as thumbnails and other files by name (review NOTES-19)."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

H = {"X-Requested-With": "NotesMCP"}
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f"
    b"\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xb0\x06\x00\x00"
    b"\x00\x00IEND\xaeB`\x82"
)


def _strip(seeded: Seeded, item_id: str) -> list[dict[str, Any]]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        for name, data in (
            ("screenshot.png", PNG),
            ("large-diagram.png", PNG),
            ("notes.txt", b"hi"),
        ):
            page.request.post(
                f"{seeded.base_url}/api/v1/items/{item_id}/attachments",
                data={"file_name": name, "content_base64": base64.b64encode(data).decode()},
                headers=H,
            )
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("[data-att-open]").first.click()
        page.locator(".v-thumb").first.wait_for()
        thumbs: list[dict[str, Any]] = page.locator(".v-thumb").evaluate_all(
            """els => els.map(e => ({
              img: e.querySelectorAll('img').length,
              name: e.getAttribute('aria-label'),
              text: e.innerText.trim(),
              current: e.getAttribute('aria-current'),
              fits: e.scrollWidth <= e.clientWidth + 1,
            }))"""
        )
        browser.close()
    return thumbs


async def test_the_strip_tells_files_apart(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Viewer item", is_task=False)
    thumbs = await asyncio.to_thread(_in_browser_thread, lambda: _strip(seeded, str(item.id)))
    by_name = {t["name"]: t for t in thumbs}
    assert set(by_name) == {"screenshot.png", "large-diagram.png", "notes.txt"}
    assert by_name["screenshot.png"]["img"] == 1 and by_name["large-diagram.png"]["img"] == 1
    assert by_name["notes.txt"]["img"] == 0 and "notes.txt" in by_name["notes.txt"]["text"]
    assert [t["current"] for t in thumbs].count("true") == 1
    assert all(t["fits"] for t in thumbs)
