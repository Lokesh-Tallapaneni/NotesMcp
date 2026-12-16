# ruff: noqa: E501, F811
"""Account row, this-browser sign-out and the 'Session ended' notice in a real browser (design A08)."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._item_routes import ITEM_EDITS, only_edits  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE, Server, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        page.goto(f"{server.base_url}/today")
        out["row_before_sign_in"] = page.locator("#account").is_hidden()
        page.goto(f"{server.base_url}/settings/login?next=/today")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.check("input[name=remember]")
        page.keyboard.press("Enter")
        page.wait_for_url("**/today")
        row = page.locator("#account")
        expect(row).to_be_visible()
        cookies = {c["name"]: c for c in ctx.cookies()}
        import time as _t

        out["remembered"] = cookies["notesmcp_session"]["expires"] - _t.time() > 25 * 24 * 3600
        row.get_by_role("button", name="Sign out").click()
        page.wait_for_url("**/settings/login?signed_out=1")
        out["notice"] = page.locator("[role=status]").inner_text()
        page.goto(f"{server.base_url}/today")
        out["row_after"] = page.locator("#account").is_hidden()
        out["cookies_after"] = sorted(
            c["name"] for c in ctx.cookies() if c["name"] in ("notesmcp_session", "nm_signed_in")
        )
        browser.close()
    return out


async def test_s06_account_row_signs_out_this_browser_and_says_so(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out["row_before_sign_in"] is True and out["row_after"] is True
    assert "You are signed out." in out["notice"] and out["cookies_after"] == []
    assert out["remembered"] is True


def _sign_out_from(server: Server, path: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next={quote(path, safe='/')}")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url(lambda url: "/settings/login" not in url)
        page.locator("#account").get_by_role("button", name="Sign out").click()
        page.wait_for_url("**/settings/login?signed_out=1", timeout=5000)
        url = page.url
        browser.close()
    return url


@pytest.mark.parametrize(
    "path", ["/settings", "/settings?tab=sources", "/sources", "/projects", "/tags", "/activity"]
)
async def test_sign_out_works_on_pages_with_their_own_forms(unlocked: Server, path: str) -> None:
    url = await asyncio.to_thread(_in_browser_thread, lambda: _sign_out_from(unlocked, path))
    assert url.endswith("/settings/login?signed_out=1")


def _session_ended(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/today")
        page.route(
            ITEM_EDITS,
            only_edits(
                lambda r: r.fulfill(
                    status=401,
                    content_type="application/json",
                    body='{"code":"session_required","message":"x"}',
                )
            ),
        )
        page.evaluate(
            "NM.api('/api/v1/items/abc', {method: 'PATCH', body: {done: true}}).catch(function () {})"
        )
        toast = page.locator(".toast.show", has_text="Session ended · Sign in")
        expect(toast).to_be_visible()  # shown before we are sent away
        out["still_on_page"] = "/settings/login" not in page.url
        page.wait_for_url("**/settings/login?next=*", timeout=5000)
        out["redirected"] = True
        browser.close()
    return out


async def test_s07_a_401_shows_session_ended_before_redirecting(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _session_ended(unlocked))
    assert out == {"still_on_page": True, "redirected": True}


def _sign_in_page(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/today")
        out["heading"] = page.get_by_role("heading", level=1).inner_text()
        field = page.get_by_label("Master key", exact=True)
        field.fill(PASSPHRASE)
        show = page.get_by_role("button", name="Show master key")
        show.click()
        # The long key can be read back to check it; Hide covers it again.
        out["shown"] = (field.get_attribute("type"), field.input_value() == PASSPHRASE)
        out["focus_kept"] = page.evaluate("document.activeElement.id")
        page.get_by_role("button", name="Hide master key").click()
        out["hidden"] = field.get_attribute("type")
        page.get_by_role("button", name="Show master key").click()
        # Submitting while shown still signs in; the field is a password field again first.
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_url("**/today")
        browser.close()
    return out


async def test_the_sign_in_page_says_sign_in_and_can_show_the_key(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sign_in_page(unlocked))
    assert out["heading"] == "Sign in to NotesMCP", out
    assert out["shown"] == ("text", True) and out["focus_kept"] == "passphrase", out
    assert out["hidden"] == "password", out
