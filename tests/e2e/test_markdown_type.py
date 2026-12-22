# ruff: noqa: E501
"""Rendered markdown and titles use the type roles from typography.md, never browser defaults."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Body headings sit one level below the page title: "#" renders as h2.
BODY = "Intro\n\n# Incident runbook\n\n## Before you start\n\n### Owners\n\n```\nrestart api\ncheck logs\n```\n"
FONT = "(s) => { const c = getComputedStyle(document.querySelector(s)); return c.fontWeight + ' ' + c.fontSize + '/' + c.lineHeight; }"


def _type(seeded: Seeded, item_id: str) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#body-view h2")).to_be_visible()
        for sel in (
            "#body-view h2",
            "#body-view h3",
            "#body-view h4",
            "#body-view pre",
            "#body-view pre code",
        ):
            out[sel] = page.evaluate(FONT, sel)
        page.goto(f"{seeded.base_url}/notes")
        expect(page.locator(".note-row b").first).to_be_visible()
        out["note row"] = page.evaluate(FONT, ".note-row b").split(" ")[0]
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{seeded.base_url}/item/{item_id}")
        expect(phone.locator("#title")).to_be_visible()
        out["phone item title"] = phone.evaluate(FONT, "#title")
        phone.goto(f"{seeded.base_url}/notes?note={item_id}")
        expect(phone.locator(".note-title")).to_be_visible()
        out["phone note title"] = phone.evaluate(FONT, ".note-title")
        browser.close()
    return out


async def test_markdown_headings_code_and_titles_use_the_type_roles(seeded: Seeded) -> None:  # noqa: F811
    note = await seeded.svc.add_item(title="Handbook", body=BODY, is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _type(seeded, str(note.id)))
    assert out == {
        "#body-view h2": "500 20px/28px",
        "#body-view h3": "500 16px/24px",
        "#body-view h4": "500 14px/20px",
        "#body-view pre": "400 14px/22px",
        "#body-view pre code": "400 14px/22px",
        "note row": "500",
        "phone item title": "500 28px/36px",
        "phone note title": "500 28px/36px",
    }
