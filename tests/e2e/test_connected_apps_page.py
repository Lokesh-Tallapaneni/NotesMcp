"""Settings › API keys lists connected apps: limit one, disconnect one, and the address warning."""  # noqa: RUF002

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from tests.e2e.test_connect_wizard import PASSPHRASE  # noqa: E402
from tests.e2e.test_oauth_approval import oauth_server  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.oauth_helpers import RESOURCE, connect_app  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(base: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.set_default_timeout(8000)
        page.goto(f"{base}/settings/login?next=/settings?tab=keys")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        row = page.locator("[data-app-rows] tr")
        row.wait_for()
        out["row"] = row.inner_text()
        out["address"] = page.locator("[data-app-address]").inner_text()
        page.get_by_role("button", name="Copy address").click()
        out["copied"] = page.locator(".toast").last.inner_text()
        out["whole"] = row.locator("[data-key-reach]").inner_text()
        row.get_by_role("button", name="Actions for Claude").click()
        page.get_by_role("menuitem", name="Edit limits").click()
        dialog = page.locator("#limits-dialog")
        dialog.get_by_role("button", name="Add a project").click()
        dialog.get_by_role("button", name="Save limits").click()
        page.locator(".toast", has_text="Limits saved: Claude").wait_for()
        row.locator("[data-key-reach]", has_text="Acme").wait_for()
        out["reach"] = row.locator("[data-key-reach]").inner_text()
        page.goto(f"{base}/settings?tab=network")
        note = page.locator("[data-apps-note]")
        page.locator("input[name=mode][value=internet]").check()
        page.locator("#reach-url").fill("https://other.example")
        note.wait_for()
        out["warning"] = note.inner_text()
        page.goto(f"{base}/settings?tab=keys")
        row.get_by_role("button", name="Actions for Claude").click()
        page.get_by_role("menuitem", name="Disconnect…").click()
        out["asks"] = page.locator("#revoke-dialog").inner_text()
        page.locator("#revoke-dialog").get_by_role("button", name="Disconnect").click()
        page.locator(".toast", has_text="Disconnected: Claude").wait_for()
        out["left"] = page.get_by_text("Connected apps").count()
        browser.close()
    return out


async def test_connected_apps_page(oauth_server: LiveServer) -> None:  # noqa: F811
    await connect_app(oauth_server.app.state.service.cache)
    base = f"http://{oauth_server.authority}"
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(base))
    assert "Claude" in str(out["row"]) and "claude.ai" in str(out["row"])
    assert out["address"] == RESOURCE
    assert out["copied"]
    assert out["whole"] == "Every project"
    assert out["reach"] == "Acme (write)"
    assert "disconnects 1 connected app" in str(out["warning"])
    assert "Disconnect Claude?" in str(out["asks"])
    assert "Read and change · Acme (write) · connected " in str(out["asks"])
    assert out["left"] == 0
