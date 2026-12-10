# ruff: noqa: E501, F811
"""The comment box is several lines high and a web address in a comment is a link (review NOTES-16)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

COMMENT = "Runbook is at https://example.com/runbooks/platform. Ping me <b>after</b>."


def _comments(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        box = page.locator("#cm-text")
        expect(box).to_be_visible()
        out["box_height"] = box.evaluate("e => e.getBoundingClientRect().height")
        box.fill(COMMENT)
        page.locator("#cm-send").click()
        body = page.locator("#cm-list [data-cm-body]").first
        expect(body).to_contain_text("Runbook is at")
        link = body.locator("a")
        out["links"] = link.count()
        out["href"] = link.first.get_attribute("href") if out["links"] else None
        out["rel"] = link.first.get_attribute("rel") if out["links"] else None
        out["text"] = body.inner_text()
        out["bold"] = body.locator("b").count()
        browser.close()
    return out


async def test_the_comment_box_has_room_and_addresses_become_links(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Platform handbook", body="text", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _comments(seeded, str(item.id)))
    assert out["box_height"] >= 60
    assert out["links"] == 1
    assert out["href"] == "https://example.com/runbooks/platform"
    assert out["rel"] == "noopener noreferrer"
    assert out["bold"] == 0 and "<b>after</b>" in out["text"]
