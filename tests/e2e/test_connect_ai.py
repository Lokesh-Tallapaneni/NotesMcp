# ruff: noqa: F811
"""C3 in a browser: pick a tool, get a key and the exact text to paste (design C03)."""

from __future__ import annotations

import asyncio
from typing import Any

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


def _phone_flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dmcp")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=mcp")
        page.get_by_role("button", name="Show QR code").click()
        expect(page.locator("#phone-qr svg")).to_be_visible()
        out["qr_size"] = page.locator("#phone-qr svg").bounding_box()["width"] > 100
        out["address_line"] = page.locator("#phone-out").inner_text()
        page.get_by_role("tab", name="API keys").click()
        expect(page.locator("#pane")).to_contain_text("Phone (connected from Settings)")
        out["person_kind"] = "Your app" in page.locator("#pane").inner_text()
        browser.close()
    return out


async def _phone_addresses() -> list[str]:
    return ["192.0.2.55"]


@pytest.fixture
def listens_everywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server bound to every interface with one LAN address, set before the server is built."""
    monkeypatch.setenv("NOTESMCP_WEB_HOST", "0.0.0.0")
    monkeypatch.setattr("notesmcp.services.connect_phone.local_addresses", _phone_addresses)


async def test_s07_connect_a_phone_shows_a_qr_code_and_a_person_key(
    listens_everywhere: None, unlocked: Server
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _phone_flow(unlocked))
    assert out["qr_size"] is True and out["person_kind"] is True
    assert "The phone will connect to" in out["address_line"]


def _unreachable_flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dmcp")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=mcp")
        page.get_by_role("button", name="Show QR code").click()
        expect(page.locator("#phone-out [role=alert]")).to_be_visible()
        out["warning"] = page.locator("#phone-out").inner_text()
        out["access_link"] = page.locator("#phone-out a").get_attribute("href")
        out["qr_shown"] = page.locator("#phone-qr").count() > 0
        page.get_by_role("tab", name="API keys").click()
        out["phone_key_made"] = (
            "Phone (connected from Settings)" in page.locator("#pane").inner_text()
        )
        browser.close()
    return out


async def test_n3_a_server_on_this_computer_only_warns_and_makes_no_key(
    unlocked: Server,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _unreachable_flow(unlocked))
    assert "open on this computer only" in out["warning"]
    assert "My home network" in out["warning"] and "NOTESMCP_WEB_HOST" not in out["warning"]
    assert out["access_link"] == "/settings?tab=network"
    assert out["qr_shown"] is False and out["phone_key_made"] is False


def _limited(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3Dmcp")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=mcp")
        made = page.request.post(
            f"{server.base_url}/api/v1/projects", data={"name": "Ops"}, headers=hdr
        )
        assert made.ok, made.text()
        ops = made.json()["id"]
        page.reload()
        more = page.locator("[data-ai-limits]")
        page.get_by_role("button", name="Another computer").click()
        # A key acting as you cannot be limited, so the choice hides while that is ticked.
        page.get_by_label("Apply its changes without review").check()
        out["hidden_when_direct"] = more.is_hidden()
        page.get_by_label("Apply its changes without review").uncheck()
        more.locator("summary").click()
        more.get_by_role("button", name="Add a project").click()
        more.get_by_role("button", name="Read", exact=True).click()
        page.get_by_role("group", name="AI tool").get_by_role("button", name="Cursor").click()
        page.get_by_role("button", name="Make a key for Cursor").click()
        out_box = page.locator("[data-ai-out]")
        expect(out_box).to_contain_text("Bearer nmcp_")
        out["said"] = out_box.inner_text()
        keys = page.request.get(f"{server.base_url}/api/v1/api-keys", headers=hdr)
        cursor = next(k for k in keys.json()["items"] if k["label"].startswith("Cursor"))
        out["projects"] = [(p["project_id"], p["access"]) for p in cursor["projects"]]
        out["ops"] = ops
        browser.close()
    return out


async def test_a_tool_can_be_connected_with_limits_in_one_place(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _limited(unlocked))
    assert out["hidden_when_direct"] is True, out
    assert "Reaches only Ops (read)." in out["said"], out
    assert out["projects"] == [(out["ops"], "read")], out
