# ruff: noqa: F811
"""C13: on a phone, holding the bar picks up to four tabs; Menu keeps the rest."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

TABS = ".tabbar a:not([hidden]) > span:first-of-type"


def _saved(page: Any, change: Callable[[], None]) -> None:
    """Make one tab change and wait until the server has stored it, so a reload reads it."""
    with page.expect_response(
        lambda r: r.url.endswith("/api/v1/settings/phone-tabs") and r.request.method == "PUT"
    ) as put:
        change()
    assert put.value.ok, put.value.status


def _pick(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        page.goto(f"{server.base_url}/tasks")
        bar = page.locator(".tabbar")
        box = bar.locator("a[data-tab-key='today']").bounding_box()
        assert box
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.wait_for_timeout(700)
        page.mouse.up()
        dialog = page.get_by_role("dialog", name="Bottom bar")
        expect(dialog).to_be_visible()
        out["stayed"] = page.url.endswith("/tasks")
        review = dialog.get_by_label("Review")
        out["review_locked_at_four"] = review.is_disabled()
        _saved(page, lambda: dialog.get_by_label("Notes").uncheck())
        _saved(page, review.check)
        expect(page.locator(TABS)).to_have_text(["Today", "Inbox", "Review", "Tasks"])
        out["menu_badge_hidden"] = page.locator("#tab-menu [data-count='review']").is_hidden()
        dialog.get_by_role("button", name="Done").click()
        expect(dialog).to_be_hidden()
        page.goto(f"{server.base_url}/notes")
        out["after_reload"] = page.locator(TABS).all_inner_texts()
        out["menu_current_on_notes"] = page.locator("#tab-menu").get_attribute("aria-current")
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dappearance")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=appearance")
        picker = page.locator("#tab-picker")
        picker.get_by_label("Notes").wait_for()
        _saved(page, lambda: picker.get_by_label("Review").uncheck())
        _saved(page, lambda: picker.get_by_label("Notes").check())
        expect(picker.locator("[data-tabs-note]")).to_have_text(
            "Saved for every device you sign in from."
        )
        page.goto(f"{server.base_url}/today")
        out["restored"] = page.locator(TABS).all_inner_texts()
        browser.close()
    return out


async def test_holding_the_bar_picks_its_tabs(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _pick(unlocked))
    assert out["stayed"] is True
    assert out["review_locked_at_four"] is True
    assert out["menu_badge_hidden"] is True
    assert out["after_reload"] == ["Today", "Inbox", "Review", "Tasks"]
    assert out["menu_current_on_notes"] == "true"
    assert out["restored"] == ["Today", "Inbox", "Tasks", "Notes"]


def _two_quick_changes(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        page.goto(f"{server.base_url}/tasks")
        held: list[Any] = []

        def hold_first(route: Any) -> None:
            if route.request.method == "GET" or held:
                route.continue_()
            else:
                held.append(route)

        page.route("**/settings/phone-tabs", hold_first)
        page.locator(".tabbar").dispatch_event("contextmenu")
        dialog = page.get_by_role("dialog", name="Bottom bar")
        dialog.get_by_label("Notes").uncheck()
        dialog.get_by_label("Tasks").uncheck()
        # The first save fails after the second was chosen.
        held[0].fulfill(status=503, content_type="application/json", body="{}")
        expect(page.locator(TABS)).to_have_text(["Today", "Inbox"])
        shown = page.locator(TABS).all_inner_texts()
        page.goto(f"{server.base_url}/today")
        stored = page.locator(TABS).all_inner_texts()
        browser.close()
    return {"shown": shown, "stored": stored}


async def test_a_failed_save_rolls_back_to_what_the_server_holds(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _two_quick_changes(unlocked))
    assert out["shown"] == out["stored"] == ["Today", "Inbox"]
