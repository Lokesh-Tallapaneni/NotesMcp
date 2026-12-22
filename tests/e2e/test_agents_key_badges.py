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
    # A person's key has an empty badge slot (no "YO"); only an agent's is marked.
    assert out == {"My phone": "", "Claude laptop": "AI"}, out


H = {"X-Requested-With": "NotesMCP"}


def _refusals(seeded: Seeded, item_id: str, tokens: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for token in tokens.values():
            refused = page.request.patch(
                f"{base}/api/v1/items/{item_id}",
                data={"archived": True},
                headers={**H, "Authorization": f"Bearer {token}"},
            )
            assert refused.status == 403, refused.text()
        page.goto(f"{base}/activity")
        page.get_by_label("Kind of change").select_option("refused")
        for label in tokens:
            row = page.locator("#list .row", has_text=label).first
            expect(row).to_be_visible()
            out[label] = row.locator(".who").inner_text()
        browser.close()
    return out


async def test_a_refused_write_is_marked_by_who_tried(seeded: Seeded) -> None:
    # A read-only key of a person's own app was drawn as AI when it was refused a write.
    item = await seeded.svc.add_item(title="Shared list", is_task=True)
    cache = seeded.svc.cache
    tablet = await ak.mint(cache, label="My tablet", scope="read", kind="person")
    reader = await ak.mint(cache, label="Claude reader", scope="read")
    tokens = {"My tablet": tablet.token, "Claude reader": reader.token}
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _refusals(seeded, str(item.id), tokens)
    )
    assert out == {"My tablet": "", "Claude reader": "AI"}, out
