# ruff: noqa: F811
"""C31: on a phone the Agents keys table stacks into labelled cards; Last action is a sentence."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security import api_keys as ak  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

H = {"X-Requested-With": "NotesMCP"}


def _agents(seeded: Seeded, item_id: str, token: str, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 844}).new_page()
        edited = page.request.patch(
            f"{seeded.base_url}/api/v1/items/{item_id}",
            data={"title": "Renamed by Claude"},
            headers={**H, "Authorization": f"Bearer {token}"},
        )
        assert edited.status == 200, edited.text()
        page.goto(f"{seeded.base_url}/agents")
        row = page.locator("table.grid tr", has_text="Claude laptop").first
        expect(row).to_be_visible()
        out = {
            "row": row.inner_text(),
            "overflow": page.evaluate("document.documentElement.scrollWidth - innerWidth"),
            "clipped": row.evaluate(
                "r => [...r.cells].filter(c => c.getBoundingClientRect().right > innerWidth + 1)"
                ".length"
            ),
            "labels": row.locator(".cell-label:visible").all_inner_texts(),
        }
        browser.close()
    return out


async def test_on_a_phone_agent_rows_stack_and_say_the_last_action(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Shared list", is_task=True)
    key = await ak.mint(seeded.svc.cache, label="Claude laptop", scope="write", kind="agent")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _agents(seeded, str(item.id), key.token, 390)
    )
    assert out["overflow"] <= 0, out
    assert out["clipped"] == 0, out
    assert out["labels"] == ["Access", "Status", "Changes today", "Last action"], out
    assert "Edited an item" in out["row"], out
    assert "update_item" not in out["row"], out


async def test_on_a_desktop_the_last_action_is_a_sentence_too(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Shared list", is_task=True)
    key = await ak.mint(seeded.svc.cache, label="Claude laptop", scope="write", kind="agent")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _agents(seeded, str(item.id), key.token, 1280)
    )
    assert "Edited an item" in out["row"], out
    assert out["labels"] == [], out
