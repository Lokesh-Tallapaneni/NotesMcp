"""An error sits under the field it is about, is tied to it, and focus moves there."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, unlocked  # noqa: E402, F401
from tests.e2e.test_records_ui import World, world  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

# The focused element, and how the named field is tied to an error.
TIED = """(sel) => { const el = document.querySelector(sel);
  const said = el.getAttribute('aria-describedby');
  return { focused: document.activeElement === el, invalid: el.getAttribute('aria-invalid'),
           says: said ? document.getElementById(said).textContent : null }; }"""


def _settings(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "keys")
        page.get_by_role("button", name="New key").click()
        form = page.locator("#mint-form")
        form.locator("input[name=label]").fill("   ")
        form.get_by_role("button", name="Create key").click()
        expect(page.locator("#mint-form [aria-invalid=true]")).to_have_count(1)
        out["mint"] = page.evaluate(TIED, "#mint-form input[name=label]")
        out["pane_error"] = page.locator("#err").inner_text()
        login = browser.new_context().new_page()
        login.goto(f"{server.base_url}/settings/login")
        login.fill("input[name=passphrase]", "not the key")
        login.keyboard.press("Enter")
        expect(login.locator("[role=alert]")).to_be_visible()
        out["login"] = login.evaluate(TIED, "#passphrase")
        browser.close()
    return out


async def test_settings_errors_sit_under_their_field(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _settings(unlocked))
    assert out["mint"] == {
        "focused": True,
        "invalid": "true",
        "says": "Give the key a label, such as the tool's name.",
    }
    assert out["pane_error"] == ""
    assert out["login"]["invalid"] == "true" and out["login"]["focused"] is True
    assert out["login"]["says"]


def _record(world: World) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{world.base_url}/records/{world.project}/Job")
        page.locator("#rec-new").click()
        expect(page.locator("#record-form")).to_be_visible()
        page.locator("#record-save").click()
        expect(page.locator('[data-error-for="title"]')).to_contain_text("required")
        out = page.evaluate(TIED, '#record-form [name="title"]')
        actions = page.locator("#record-dialog .dialog-actions").bounding_box()
        out["actions_in_view"] = actions["y"] + actions["height"] <= 900
        out["notes_height"] = page.locator(
            '#record-form textarea[name="description"]'
        ).bounding_box()["height"]
        browser.close()
        return out


async def test_a_record_form_error_takes_focus_to_its_field(world: World) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _record(world))
    assert out["focused"] is True and out["invalid"] == "true" and "required" in out["says"]
    assert out["actions_in_view"] is True and out["notes_height"] >= 60
