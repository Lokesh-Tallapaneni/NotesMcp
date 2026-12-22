# ruff: noqa: E501
"""Settings says what is true, names what it did in a toast, keeps the tab in the URL and shows a new key whole."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 1280, "height": 900},
            permissions=["clipboard-read", "clipboard-write"],
        ).new_page()
        _sign_in(page, server, "keys")
        out["subs"] = page.locator(".page-head .page-sub").count()
        page.locator("#tab-webhooks").click()
        out["url"] = page.url.split("?", 1)[1]
        page.locator("#tab-keys").click()
        page.get_by_role("button", name="New key").click()
        form = page.locator("#mint-form")
        form.locator("input[name=label]").fill("laptop")
        form.get_by_role("button", name="Create key").click()
        token = page.get_by_label("New API key")
        expect(token).to_be_visible()
        out["token_font"] = token.evaluate("(el) => getComputedStyle(el).fontFamily")
        page.get_by_role("button", name="Copy key").click()
        expect(page.locator(".toast", has_text="Copied: key for laptop")).to_be_visible()
        out["copied"] = page.evaluate("navigator.clipboard.readText()") == token.input_value()
        page.locator("tr", has_text="laptop").get_by_role("button", name="Revoke").click()
        page.locator("#revoke-type").fill("laptop")
        page.get_by_role("button", name="Revoke key").click()
        expect(page.locator(".toast", has_text="Revoked: laptop")).to_be_visible()
        phone = browser.new_context(viewport={"width": 320, "height": 700}).new_page()
        _sign_in(phone, server, "appearance")
        out["phone_tab_in_view"] = phone.locator("#tab-appearance").evaluate(
            "(t) => { const s = t.closest('#tabs').getBoundingClientRect(), b = t.getBoundingClientRect(); return b.left >= s.left - 1 && b.right <= s.right + 1; }"
        )
        phone.goto(f"{server.base_url}/settings?tab=keys")
        phone.get_by_role("button", name="New key").click()
        phone.locator("#mint-form input[name=label]").fill("phone")
        phone.get_by_role("button", name="Create key").click()
        box = phone.get_by_label("New API key")
        expect(box).to_be_visible()
        out["phone_key_whole"] = box.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        browser.close()
    return out


async def test_settings_tells_the_truth_and_keeps_its_place(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out["subs"] == 0, "the page title names the page; each card has its own Save"
    assert out["url"] == "tab=webhooks"
    assert "mono" in out["token_font"].lower()
    assert out["copied"] is True
    assert out["phone_tab_in_view"] is True and out["phone_key_whole"] is True
