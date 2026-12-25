# ruff: noqa: F811
"""Reverting a whole run of agent changes asks first and names how many."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security.scope import acting_as  # noqa: E402
from tests.e2e.test_live_activity import AGENT  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _group_revert(seeded: Seeded) -> None:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        rows = page.locator("#list [data-revert]")
        expect(rows).to_have_count(3)
        page.locator("[data-undo-group]").click()
        dialog = page.locator("#confirm-dialog")
        expect(dialog).to_contain_text("Revert 3 changes?")
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_be_hidden()
        expect(rows).to_have_count(3)
        page.locator("[data-undo-group]").click()
        page.locator("#confirm-ok").click()
        expect(rows).to_have_count(0)
        browser.close()


async def test_a_group_revert_asks_first_and_names_the_count(seeded: Seeded) -> None:
    with acting_as(AGENT):
        item = await seeded.svc.add_item(title="Plan", body="A", is_task=True)
        await seeded.svc.update_item(item.id, body="B")
        await seeded.svc.update_item(item.id, body="C")
    await asyncio.to_thread(_in_browser_thread, lambda: _group_revert(seeded))


def _keep_all_then_undo(seeded: Seeded) -> None:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        rows = page.locator("#list [data-revert]")
        expect(rows).to_have_count(2)
        page.locator("#mark-all-read").click()
        expect(rows).to_have_count(0)
        page.locator(".toast").last.get_by_role("button", name="Undo").click()
        expect(rows).to_have_count(2)
        browser.close()


async def test_keeping_everything_can_be_undone(seeded: Seeded) -> None:
    with acting_as(AGENT):
        item = await seeded.svc.add_item(title="Plan", body="A", is_task=True)
        await seeded.svc.update_item(item.id, body="B")
    await asyncio.to_thread(_in_browser_thread, lambda: _keep_all_then_undo(seeded))


def _revert_after_a_redraw(seeded: Seeded) -> None:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        rows = page.locator("#list [data-revert]")
        expect(rows).to_have_count(3)
        page.locator("[data-undo-group]").click()
        expect(page.locator("#confirm-dialog")).to_contain_text("Revert 3 changes?")
        page.evaluate(
            """() => {
              const button = document.querySelector('[data-undo-group]');
              button.replaceWith(button.cloneNode(true));
            }"""
        )
        page.locator("#confirm-ok").click()
        expect(rows).to_have_count(0)
        browser.close()


async def test_a_group_revert_runs_when_the_list_was_redrawn_meanwhile(seeded: Seeded) -> None:
    with acting_as(AGENT):
        item = await seeded.svc.add_item(title="Plan", body="A", is_task=True)
        await seeded.svc.update_item(item.id, body="B")
        await seeded.svc.update_item(item.id, body="C")
    await asyncio.to_thread(_in_browser_thread, lambda: _revert_after_a_redraw(seeded))
