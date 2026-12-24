# ruff: noqa: E501, F811
"""E3 in a browser: capture with a time, turn reminders on, get a notification (design E03)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# A stand-in Notification that records what the page asks to show.
FAKE_NOTIFICATION = """
window.__shown = [];
window.Notification = function (title, opts) { window.__shown.push([title, (opts || {}).body || ""]); };
Object.defineProperty(window.Notification, "permission", { get: function () { return localStorage.getItem("__perm") || "default"; } });
window.Notification.requestPermission = function () { var answer = window.__answer || "granted"; localStorage.setItem("__perm", answer); return Promise.resolve(answer); };
"""


def _sign_in(page: Any, server: Server) -> None:
    page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dreminders")
    page.fill("input[name=passphrase]", PASSPHRASE)
    page.keyboard.press("Enter")
    page.wait_for_url("**/settings?tab=reminders")


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(FAKE_NOTIFICATION)
        page = context.new_page()
        _sign_in(page, server)
        due = (datetime.now(UTC) + timedelta(minutes=20)).isoformat()
        page.request.post(
            f"{server.base_url}/api/v1/items",
            data={"title": "Call the dentist", "is_task": True, "due": due},
        )
        page.request.post(
            f"{server.base_url}/api/v1/items", data={"title": "Date only", "is_task": True}
        )
        expect(page.locator("#rem-state-line")).to_contain_text("Off.")
        # When to remind is asked once reminders are on.
        expect(page.locator("#rem-lead")).to_have_count(0)
        page.get_by_role("button", name="Turn on reminders").click()
        expect(page.locator("#rem-state-line")).to_have_text("On")
        page.locator("#rem-lead").select_option("60")
        expect(page.get_by_role("button", name="Send a test")).to_be_visible()
        out["lead_kept"] = page.locator("#rem-lead").input_value()
        # turning it on announces the task due in 20 minutes, once
        for _ in range(40):
            if page.evaluate("window.__shown.length"):
                break
            page.wait_for_timeout(200)
        out["shown"] = page.evaluate("window.__shown")
        page.goto(f"{server.base_url}/today")
        page.wait_for_selector("#capture-input")
        page.wait_for_timeout(1500)
        out["shown_after"] = len(page.evaluate("window.__shown"))
        page.reload()
        page.wait_for_selector("#capture-input")
        page.wait_for_timeout(1500)
        out["shown_reload"] = len(page.evaluate("window.__shown"))
        page.goto(f"{server.base_url}/settings?tab=reminders")
        page.get_by_role("button", name="Turn off").click()
        expect(page.locator("#rem-state-line")).to_contain_text("Off.")
        browser.close()
    return out


async def test_s01_reminder_fires_once_and_can_be_turned_off(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out["lead_kept"] == "60"
    assert [s[0] for s in out["shown"]] == ["Call the dentist"]
    assert out["shown_after"] == 0 and out["shown_reload"] == 0


def _blocked(server: Server) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script("window.__answer = 'denied';" + FAKE_NOTIFICATION)
        page = context.new_page()
        _sign_in(page, server)
        page.get_by_role("button", name="Turn on reminders").click()
        expect(page.locator("#rem-state")).to_contain_text("blocks")
        text = page.locator("#rem-state").inner_text()
        # The browser will not ask again, so the button that cannot succeed is gone; Reload is next.
        expect(page.get_by_role("button", name="Turn on reminders")).to_have_count(0)
        expect(page.get_by_role("button", name="Reload")).to_be_visible()
        browser.close()
    return text


async def test_s02_a_refused_permission_stays_off_and_says_why(unlocked: Server) -> None:
    assert "Allow them in the site settings, then reload" in await asyncio.to_thread(
        _in_browser_thread, lambda: _blocked(unlocked)
    )


def _blocked_before(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script("localStorage.setItem('__perm', 'denied');" + FAKE_NOTIFICATION)
        page = context.new_page()
        _sign_in(page, server)
        expect(page.locator("#rem-state")).to_contain_text("blocks")
        out = {"on_offered": page.get_by_role("button", name="Turn on reminders").count()}
        # Reminders left on from before the block: Turn off stays, a test that cannot show does not.
        page.evaluate(
            "localStorage.setItem('nm_reminders', JSON.stringify({ on: true, lead: 10 }))"
        )
        page.reload()
        expect(page.get_by_role("button", name="Turn off")).to_be_visible()
        out["test_buttons"] = page.get_by_role("button", name="Send a test").count()
        browser.close()
    return out


async def test_s02_blocked_before_the_page_opened_offers_no_turn_on(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _blocked_before(unlocked))
    assert out == {"on_offered": 0, "test_buttons": 0}


def _capture(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        box = page.locator("#capture-input")
        box.fill("Call Sam tomorrow !14:00")
        with page.expect_response(
            lambda r: r.url.endswith("/api/v1/items") and r.request.method == "POST"
        ) as made:
            box.press("Enter")
        out["item"] = made.value.json()
        browser.close()
    return out


async def test_s03_capture_with_a_time_sets_the_due_time(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _capture(seeded))
    item = out["item"]
    assert item["title"] == "Call Sam"
    due = datetime.fromisoformat(item["due_at"])
    assert (due.hour, due.minute) == (14, 0)
