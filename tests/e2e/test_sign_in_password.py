# ruff: noqa: E501, F811
"""C1 in a browser: set a password in Settings, get signed out, the key is refused, the password works."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e
MINE = "my-own-password-1"


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dprofile")
        out["asks_for"] = page.locator("label[for=passphrase]").inner_text()
        out["key_path_shown"] = (
            "master.key" in page.content() or "file" in page.locator("p.meta").last.inner_text()
        )
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=profile")
        card = page.locator("#password-form")
        expect(card).to_contain_text("Not set")
        out["warns"] = card.locator("#password-relogin").inner_text()
        card.locator("input[name=new_password]").fill(MINE)
        card.locator("input[name=confirm]").fill("typo-" + MINE)
        card.get_by_role("button", name="Set password and sign in again").click()
        expect(card.locator(".field-err")).to_be_visible()
        out["mismatch_message"] = page.locator("body").inner_text()
        card.locator("input[name=confirm]").fill(MINE)
        card.get_by_role("button", name="Set password and sign in again").click()
        page.wait_for_url("**/settings/login**")
        out["asks_for_after"] = page.locator("label[for=passphrase]").inner_text()
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        expect(page.locator("[role=alert]")).to_contain_text("Invalid password")
        page.fill("input[name=passphrase]", MINE)
        page.keyboard.press("Enter")
        page.wait_for_url(lambda url: "/settings/login" not in url)
        out["signed_in_with_password"] = "/settings/login" not in page.url
        browser.close()
    return out


async def test_s08_set_a_password_then_only_it_signs_in(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out["asks_for"] == "Master key" and out["asks_for_after"] == "Password"
    assert (
        out["warns"]
        == "Saving signs out every browser, this one included, and every phone that signed in "
        "with the password. Sign in again with the new password."
    ), out
    assert "does not match" in out["mismatch_message"]
    assert out["signed_in_with_password"] is True


def _sign_out_everywhere(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dsignin")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=signin")
        page.get_by_role("button", name="Sign out everywhere").click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_be_visible()
        out["question"] = dialog.locator("h2").inner_text()
        out["url_after_click"] = page.url
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_be_hidden()
        out["still_signed_in"] = page.evaluate(
            "async () => (await fetch('/api/v1/settings/reach')).status"
        )
        page.get_by_role("button", name="Sign out everywhere").click()
        page.get_by_role("dialog").get_by_role("button", name="Sign out every browser").click()
        page.wait_for_url("**/settings/login**")
        out["signed_out"] = True
        browser.close()
    return out


async def test_sign_out_everywhere_asks_first_and_cancel_keeps_you_signed_in(
    unlocked: Server,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sign_out_everywhere(unlocked))
    assert out["question"] == "Sign out every browser, this one included?"
    assert out["url_after_click"].endswith("/settings?tab=signin")
    assert out["still_signed_in"] == 200
    assert out["signed_out"] is True
