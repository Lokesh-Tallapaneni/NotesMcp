# ruff: noqa: F811
"""C3 in a browser: pick a tool, get a key and the exact text to paste (design C03)."""

from __future__ import annotations

import asyncio
import json
import urllib.request
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dmcp")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=mcp")
        # This computer a tool needs no key: its text shows as soon as it is picked.
        page.get_by_role("group", name="AI tool").get_by_role("button", name="Claude Code").click()
        local = page.locator("[data-ai-text]").inner_text()
        out["local_without_key"] = "/mcp" in local and "Bearer" not in local
        # The tools come from the server's list, the same panel as in the first-run steps.
        page.get_by_role("button", name="Another computer").click()
        remote = page.get_by_role("group", name="AI tool")
        remote.get_by_role("button", name="Claude Code").click()
        page.get_by_role("button", name="Make a key for Claude Code").click()
        text = page.locator("[data-ai-text]")
        expect(text).to_contain_text("claude mcp add --transport http notesmcp")
        out["has_url_and_key"] = "/mcp" in text.inner_text() and "Bearer nmcp_" in text.inner_text()
        remote.get_by_role("button", name="Cursor").click()
        page.get_by_role("button", name="Make a key for Cursor").click()
        expect(page.locator("[data-ai-text]")).to_contain_text('"headers"')
        out["cursor_json"] = '"mcpServers"' in page.locator("[data-ai-text]").inner_text()
        page.locator("[data-ai-copy]").click()
        # The hand-written config sits behind Advanced.
        out["json_hidden"] = not page.locator("#mcp-json").is_visible()
        expect(page.locator(".toast.show")).to_be_visible()  # "Copied", or why the browser refused
        # both keys now exist in the API keys tab, labelled with their tool
        page.get_by_role("tab", name="API keys").click()
        expect(page.locator("#pane")).to_contain_text("Claude Code (connected from Settings)")
        out["both_listed"] = (
            "Cursor (connected from Settings)" in page.locator("#pane").inner_text()
        )
        browser.close()
    return out


async def test_s06_connect_an_ai_tool_end_to_end(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out == {
        "local_without_key": True,
        "has_url_and_key": True,
        "cursor_json": True,
        "json_hidden": True,
        "both_listed": True,
    }


def _boxes(page: Any) -> dict[str, Any]:
    """Where each part of the page sits; the same in every state of Settings, Phone."""
    return dict(
        page.evaluate(
            """() => Object.fromEntries(['.set-title', '.phone-connect', '#phone-tile',
            '.phone-how ol', '#phone-admin', '#phone-status'].map(q => {
                const r = document.querySelector(q).getBoundingClientRect();
                const at = [r.x, r.y + scrollY, q === '#phone-status' ? 0 : r.height];
                return [q, at.map(Math.round).join()]; }))"""
        )
    )


def _use_phone(base_url: str, link: str, name: str) -> None:
    token = parse_qs(urlsplit(link).query)["key"][0]
    req = urllib.request.Request(
        f"{base_url}/api/v1/api-keys/current",
        data=json.dumps({"device_name": name}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="PATCH",
    )
    with urllib.request.urlopen(req) as answer:
        assert answer.status == 204


def _phone_flow(server: Server, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dphone")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=phone")
        show = page.get_by_role("button", name="Show QR code")
        expect(show).to_be_visible()
        states = [_boxes(page)]
        with page.expect_response("**/api-keys/phone") as made:
            show.click()
        expect(page.locator("#phone-qr svg")).to_be_visible()
        states.append(_boxes(page))
        out["qr"] = page.evaluate(
            """() => { const s = document.querySelector('#phone-qr svg');
            const t = document.querySelector('#phone-tile');
            const a = s.getBoundingClientRect(), b = t.getBoundingClientRect(), c = s.getBBox();
            const v = s.viewBox.baseVal;
            return a.width > 190 && a.top >= b.top && a.bottom <= b.bottom
                && c.width <= v.width; }"""
        )
        out["waiting"] = page.locator("#phone-status").inner_text()
        # A new code that could not be made leaves the old one, and the tick says what it allows.
        tick = page.get_by_label("Let this phone run agents")
        page.route(
            "**/api-keys/phone",
            lambda r: r.abort() if r.request.method == "POST" else r.continue_(),
        )
        tick.focus()
        page.keyboard.press("Space")
        expect(tick).not_to_be_checked()
        expect(tick).to_be_focused()
        expect(page.locator("#phone-qr svg")).to_be_visible()
        page.unroute("**/api-keys/phone")
        page.keyboard.press("Space")
        expect(tick).to_be_enabled()
        expect(tick).to_be_checked()
        expect(tick).to_be_focused()
        states.append(_boxes(page))
        with page.expect_response("**/api-keys/phone"):
            tick.click()
        expect(tick).to_be_enabled()
        # Hidden, the code still works, so the page lists it until it is removed.
        page.get_by_role("button", name="hide the code").click()
        expect(page.locator("#phone-list")).to_contain_text("Code not used yet")
        with page.expect_response("**/api-keys/phone") as made:
            page.get_by_role("button", name="Show QR code").click()
        expect(page.locator("#phone-list")).to_be_empty()
        _use_phone(server.base_url, made.value.json()["link"], "Pixel 8 <b>")
        expect(page.locator("#phone-status")).to_have_text("Pixel 8 <b> is connected.")
        expect(page.locator("#phone-qr")).to_have_count(0)
        states.append(_boxes(page))
        row = page.locator("[data-phone]")
        ask = row.get_by_role("button", name="Disconnect Pixel 8 <b>")
        before = ask.bounding_box()
        ask.click()
        cancel = row.get_by_role("button", name="Cancel")
        out["cancel_under_pointer"] = cancel.bounding_box()["x"] == before["x"]
        states.append(_boxes(page))
        cancel.click()
        expect(ask).to_be_focused()
        out["keys_page"] = page.evaluate(
            """() => fetch('/api/v1/api-keys').then(r => r.json())
                .then(d => d.items.filter(k => k.phone && !k.revoked_at).length)"""
        )
        ask.click()
        row.get_by_role("button", name="Disconnect", exact=True).click()
        expect(page.locator("#phone-list")).to_be_empty()
        states.append(_boxes(page))
        out["moved"] = [s for s in states if s != states[0]]
        out["fits"] = page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.goto(f"{server.base_url}/settings?tab=keys")
        expect(page.locator("#pane")).to_contain_text("Your phones are under Phone")
        show_dead = page.get_by_role("button", name="Show revoked (4)")
        out["hidden_from_keys"] = "Pixel 8" not in page.locator("#pane").inner_text()
        show_dead.click()
        expect(page.locator("#pane")).to_contain_text("Pixel 8 <b>")
        browser.close()
    return out


async def _phone_addresses() -> list[str]:
    return ["192.0.2.55"]


@pytest.fixture
def listens_everywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server bound to every interface with one LAN address, set before the server is built."""
    monkeypatch.setenv("NOTESMCP_WEB_HOST", "0.0.0.0")
    monkeypatch.setattr("notesmcp.services.connect_phone.local_addresses", _phone_addresses)


@pytest.mark.parametrize("width", [1280, 390])
async def test_s07_connecting_and_disconnecting_a_phone_moves_nothing(
    listens_everywhere: None, unlocked: Server, width: int
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _phone_flow(unlocked, width))
    assert out["moved"] == []
    assert out["qr"] is True and out["fits"] is True
    assert "Waiting for the phone to connect to" in out["waiting"]
    assert out["cancel_under_pointer"] is True
    assert out["keys_page"] == 1 and out["hidden_from_keys"] is True


def _unreachable_flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dphone")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=phone")
        link = page.locator("#phone-tile").get_by_role("link", name="Open Network")
        expect(link).to_be_visible()
        out["warning"] = page.locator("#phone-status").inner_text()
        out["access_link"] = link.get_attribute("href")
        out["can_make_a_code"] = page.locator("[data-phone-code]").count() > 0
        out["phone_listed"] = page.locator("[data-phone]").count() > 0
        browser.close()
    return out


def _stale_flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dphone")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=phone")
        show = page.get_by_role("button", name="Show QR code")
        # Left while the code is being made: coming back lists that key, and the button works.
        page.evaluate(
            """() => { const ask = NM.server.settings.connectPhone;
            NM.server.settings.connectPhone = admin =>
                new Promise(done => setTimeout(done, 700)).then(() => ask(admin)); }"""
        )
        show.click()
        page.locator("#tab-keys").click()
        page.locator("#tab-phone").click()
        expect(page.locator("#phone-list")).to_contain_text("Code not used yet")
        with page.expect_response("**/api-keys/phone") as made:
            show.click()
        _use_phone(server.base_url, made.value.json()["link"], "Old phone")
        expect(page.locator("#phone-status")).to_have_text("Old phone is connected.")
        # A phone that leaves by itself goes from the list while its question is open.
        with page.expect_response("**/api-keys/phone") as made:
            show.click()
        expect(page.locator("#phone-qr")).to_be_visible()
        page.get_by_role("button", name="Disconnect Old phone").click()
        expect(page.get_by_role("button", name="Cancel")).to_be_focused()
        with page.expect_response(lambda r: "/api/v1/api-keys?" in r.url):
            pass  # the page asks again every two seconds and draws the list anew
        page.wait_for_timeout(100)
        out["kept_focus"] = page.evaluate("document.activeElement.hasAttribute('data-phone-keep')")
        prefix = page.locator("[data-phone]").get_attribute("data-phone")
        page.evaluate("p => { NM.server.settings.revokeApiKey(p); }", prefix)
        expect(page.locator("[data-phone]")).to_have_count(0)
        out["errors"] = errors
        browser.close()
    return out


async def test_the_phone_list_follows_what_happens_elsewhere(
    listens_everywhere: None, unlocked: Server
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _stale_flow(unlocked))
    assert out == {"kept_focus": True, "errors": []}


async def test_n3_a_server_on_this_computer_only_says_so_and_makes_no_key(
    unlocked: Server,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _unreachable_flow(unlocked))
    assert "open on this computer only" in out["warning"]
    assert "My home network" in out["warning"]
    assert out["access_link"] == "/settings?tab=network"
    assert out["can_make_a_code"] is False and out["phone_listed"] is False
