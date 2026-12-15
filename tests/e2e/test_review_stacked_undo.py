# ruff: noqa: F811
"""One grouped Undo puts back two undone changes to the same field in the order they were made."""

from __future__ import annotations

import asyncio
import re

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security.scope import acting_as  # noqa: E402
from tests.e2e.test_live_activity import AGENT  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _undo_both_then_put_back(seeded: Seeded) -> None:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        undo = page.locator("#list [data-revert]")
        expect(undo).to_have_count(3)
        undo.first.click()
        expect(undo).to_have_count(2)
        undo.first.click()
        expect(undo).to_have_count(1)
        toast = page.locator(".toast.show", has_text=re.compile(r"\u00d72"))
        with page.expect_response(lambda r: "/restore" in r.url) as first:
            toast.get_by_role("button", name="Undo").click()
        assert first.value.ok
        expect(undo).to_have_count(3)
        browser.close()


async def test_a_grouped_undo_puts_stacked_changes_back_in_order(seeded: Seeded) -> None:
    with acting_as(AGENT):
        item = await seeded.svc.add_item(title="Plan", body="A", is_task=True)
        await seeded.svc.update_item(item.id, body="B")
        await seeded.svc.update_item(item.id, body="C")
    await asyncio.to_thread(_in_browser_thread, lambda: _undo_both_then_put_back(seeded))
    got = await seeded.svc.get_item(item.id)
    assert got.item.body == "C"
