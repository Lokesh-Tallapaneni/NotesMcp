# ruff: noqa: F811
"""Keyboard use of the Inbox: J moves, Enter opens, T and S give a row a place; no script error."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _enter_on_a_row(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{seeded.base_url}/inbox")
        page.wait_for_selector(".inbox-row")
        page.locator("body").press("j")
        page.wait_for_timeout(200)
        page.keyboard.press("Enter")
        page.wait_for_timeout(800)
        out = {"url": page.url, "errors": errors}
        browser.close()
    return out


async def test_enter_on_a_focused_inbox_row_opens_the_item(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Open me from the keyboard", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _enter_on_a_row(seeded))
    assert out["errors"] == [], out
    assert "/item/" in out["url"], out


def _place_rows(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{seeded.base_url}/inbox")
        rows = page.locator(".inbox-row")
        rows.first.wait_for()
        toasts = page.locator(".toast")
        out: dict[str, Any] = {"keys": page.locator("#inbox-keys").inner_text()}

        def row(title: str) -> Any:
            return rows.filter(has_text=title)

        row("Today me").focus()
        page.keyboard.press("t")
        sync_api.expect(toasts.last).to_contain_text("Due today: Today me")
        sync_api.expect(row("Today me")).to_have_count(0)
        row("Later me").focus()
        page.keyboard.press("s")
        sync_api.expect(toasts.last).to_contain_text("Snoozed until ")
        sync_api.expect(toasts.last).to_contain_text(": Later me")
        out["long_snooze_toast"] = toasts.last.inner_text()
        sync_api.expect(row("Later me")).to_have_count(0)
        row("Date me").hover()
        row("Date me").get_by_role("button", name="Date: Date me").click()
        picker = page.get_by_role("dialog", name="Due date")
        out["snooze_menu"] = page.locator("#snooze-menu").count()
        picker.get_by_role("textbox", name="Type a date").fill("tomorrow")
        sync_api.expect(picker.locator("#dp-preview")).not_to_be_empty()
        picker.get_by_role("textbox", name="Type a date").press("Enter")
        sync_api.expect(toasts.last).to_contain_text("Date me")
        sync_api.expect(row("Date me")).to_have_count(0)
        out["errors"] = errors
        browser.close()
    return out


async def test_today_a_long_snooze_and_a_typed_date_each_empty_an_inbox_row(seeded: Seeded) -> None:
    today = await seeded.svc.add_item(title="Today me", is_task=True)
    later_task = await seeded.svc.add_item(title="Later me", is_task=True)
    dated = await seeded.svc.add_item(title="Date me", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _place_rows(seeded))
    assert out["errors"] == [], out
    assert "T today" in out["keys"] and "S not now (3 months)" in out["keys"], out
    assert out["snooze_menu"] == 0, out
    assert (await seeded.svc.get_item(today.id)).item.due_at is not None
    later = (await seeded.svc.get_item(later_task.id)).item
    # S snoozes for about three months: the task leaves the Inbox and comes back then.
    assert later.due_at is None and later.snoozed_until is not None
    assert later.snoozed_until > datetime.now(UTC) + timedelta(days=80)
    assert (await seeded.svc.get_item(dated.id)).item.due_at is not None
