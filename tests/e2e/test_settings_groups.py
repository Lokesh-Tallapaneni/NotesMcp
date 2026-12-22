# ruff: noqa: E501
"""C29: Settings opens on Profile, and its tabs sit under Account, Connections, Security and System."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked  # noqa: E402,F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

GROUPS = {
    "Account": ["Profile", "Appearance", "Reminders"],
    "Connections": ["Sources", "MCP server", "Webhooks"],
    "Security": ["Network", "Sign-in", "API keys", "Master key"],
    "System": ["Data", "Agents"],
}


def _sign_in(page: Any, server: Server) -> None:
    page.goto(f"{server.base_url}/settings/login?next=/settings")
    page.fill("input[name=passphrase]", PASSPHRASE)
    page.keyboard.press("Enter")
    page.locator("#tabs .tab").first.wait_for()


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        # settings.js picks the tab and writes it to the address; wait for it before reading either.
        expect(page.locator("#pane").get_by_role("heading", name="Your name")).to_be_visible()
        out["selected"] = page.locator('#tabs [role="tab"][aria-selected="true"]').inner_text()
        out["url_tab"] = page.evaluate("new URL(location.href).searchParams.get('tab')")
        out["password"] = page.locator("#pane #password-form").count()
        out["groups"] = page.evaluate(
            """() => [...document.querySelectorAll('#tabs .tab-group')].map(g => [
                g.querySelector('.tab-group-h').textContent,
                [...g.querySelectorAll('[role="tab"]')].map(t => t.textContent.trim())])"""
        )
        out["tab_count"] = page.locator('#tabs [role="tab"]').count()
        # The arrow keys walk across the groups: from Reminders (end of Account) down to Sources.
        page.get_by_role("tab", name="Reminders").click()
        page.get_by_role("tab", name="Reminders").press("ArrowDown")
        out["after_arrow"] = page.locator('#tabs [role="tab"][aria-selected="true"]').inner_text()
        page.get_by_role("tab", name="Appearance").click()
        expect(page.locator("#pane").get_by_role("heading", name="Theme")).to_be_visible()
        out["name_in_appearance"] = page.locator("#pane #me-form").count()
        page.get_by_role("tab", name="Sign-in").click()
        expect(page.locator("#pane #access-form")).to_be_visible()
        out["password_in_signin"] = page.locator("#pane #password-form").count()
        # A link to an old tab still opens it.
        page.goto(f"{server.base_url}/settings?tab=mcp")
        expect(page.get_by_role("tab", name="MCP server")).to_have_attribute(
            "aria-selected", "true"
        )
        expect(page.locator("#connect-ai .panel")).to_be_visible()
        out["mcp_cards_lined_up"] = page.evaluate(
            """() => Math.abs(document.querySelector('#connect-ai .panel').getBoundingClientRect().left
                - document.querySelector('#connect-phone').getBoundingClientRect().left) < 1"""
        )
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        _sign_in(phone, server)
        out["phone_heads_hidden"] = phone.evaluate(
            "[...document.querySelectorAll('#tabs .tab-group-h')].every(h => !h.offsetParent)"
        )
        out["phone_one_line"] = phone.evaluate(
            """() => { const t = [...document.querySelectorAll('#tabs [role="tab"]')];
                return t.every(x => Math.abs(x.getBoundingClientRect().top - t[0].getBoundingClientRect().top) < 2); }"""
        )
        out["phone_no_overflow"] = phone.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth"
        )
        browser.close()
    return out


async def test_settings_opens_on_profile_with_grouped_tabs(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(locked))
    assert out["selected"] == "Profile" and out["url_tab"] == "profile"
    assert out["password"] == 1, "the sign-in password is on Profile"
    assert out["groups"] == [[k, v] for k, v in GROUPS.items()]
    assert out["tab_count"] == sum(len(tabs) for tabs in GROUPS.values())
    assert out["after_arrow"] == "Sources"
    assert out["name_in_appearance"] == 0 and out["password_in_signin"] == 0
    assert out["phone_heads_hidden"] and out["phone_one_line"] and out["phone_no_overflow"]
    assert out["mcp_cards_lined_up"], "Connect an AI tool lines up with Connect a phone"


def _agent_limits(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        page.get_by_role("tab", name="Agents").click()
        form = page.locator("#pane #agent-limits-form")
        expect(form.get_by_role("heading", name="Agent conversations")).to_be_visible()
        out["shown"] = [
            form.locator("[name=at_once]").input_value(),
            form.locator("[name=idle_minutes]").input_value(),
        ]
        out["widths"] = [
            form.locator(f"[name={n}]").evaluate("(el) => el.getBoundingClientRect().width")
            for n in ("at_once", "idle_minutes")
        ]
        form.locator("[name=at_once]").fill("5")
        form.locator("[name=idle_minutes]").fill("30")
        form.get_by_role("button", name="Save").click()
        toast = page.locator(".toast.show", has_text="Saved: 5 conversations at once")
        expect(toast).to_be_visible()
        out["toast"] = toast.inner_text()
        out["kept"] = page.request.get(f"{server.base_url}/api/v1/agents/limits").json()
        browser.close()
    return out


async def test_agent_limits_are_set_in_settings(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _agent_limits(locked))
    assert out["shown"] == ["3", "15"], "the defaults show first"
    assert out["widths"][0] == out["widths"][1] < 200, "both numbers get the same small box"
    assert "idle ones stop after 30 min" in out["toast"]
    assert out["kept"]["at_once"] == 5 and out["kept"]["idle_minutes"] == 30
