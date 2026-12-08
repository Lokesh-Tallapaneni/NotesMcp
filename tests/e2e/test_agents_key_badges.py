# ruff: noqa: F811
"""The Agents page marks only agent keys as AI; a person's own app key is not an AI tool (D-B12)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security import api_keys as ak  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _badges(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/agents")
        for label in ("My phone", "Claude laptop"):
            row = page.locator("table.grid tr", has_text=label).first
            expect(row).to_be_visible()
            out[label] = row.locator(".who").inner_text()
        browser.close()
    return out


async def test_person_keys_are_not_marked_ai(seeded: Seeded) -> None:
    await ak.mint(seeded.svc.cache, label="My phone", scope="write", kind="person")
    await ak.mint(seeded.svc.cache, label="Claude laptop", scope="write", kind="agent")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _badges(seeded))
    assert out == {"My phone": "YO", "Claude laptop": "AI"}, out
