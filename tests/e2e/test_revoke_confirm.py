"""Revoking an agent key asks you to type its name first, and says what will happen."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked  # noqa: E402,F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=keys")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        for label in ("ci-agent", "other"):
            page.get_by_role("button", name="New key").click()
            page.fill("#mint-form input[name=label]", label)
            page.get_by_role("button", name="Create key").click()
            page.locator("tr", has_text=label).wait_for()
        row = page.locator("tr", has_text="ci-agent")
        row.get_by_role("button", name="Revoke").click()
        dialog = page.get_by_role("dialog")
        dialog.wait_for()
        out["heading"] = dialog.locator("h2").inner_text()
        go = dialog.get_by_role("button", name="Revoke key")
        out["disabled_at_first"] = go.is_disabled()
        dialog.locator("#revoke-type").fill("ci-ag")
        out["disabled_when_partial"] = go.is_disabled()
        dialog.get_by_role("button", name="Cancel").click()
        dialog.wait_for(state="hidden")
        out["still_active"] = (
            page.locator("tr", has_text="ci-agent").get_by_role("button", name="Revoke").count()
        )
        row.get_by_role("button", name="Revoke").click()
        dialog.locator("#revoke-type").fill("ci-agent")
        out["enabled_when_typed"] = go.is_enabled()
        go.click()
        page.locator(".toast", has_text="Revoked: ci-agent").wait_for()
        # A revoked key waits behind Show revoked (C17), so the table shows the keys that work. Its
        # row fades out first (NM.ROW_EXIT_MS), so wait for it to leave.
        sync_api.expect(page.locator("tr", has_text="ci-agent")).to_have_count(0)
        out["hidden_after"] = page.locator("tr", has_text="ci-agent").count()
        page.get_by_role("button", name="Show revoked (1)").click()
        out["row_state"] = page.locator("tr", has_text="ci-agent").inner_text()
        out["other_untouched"] = (
            page.locator("tr", has_text="other").get_by_role("button", name="Revoke").count()
        )
        browser.close()
    return out


async def test_revoking_a_key_needs_its_name_typed(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(locked))
    assert out["heading"] == "Revoke ci-agent's key?"
    assert out["disabled_at_first"] is True and out["disabled_when_partial"] is True
    assert out["still_active"] == 1
    assert out["enabled_when_typed"] is True
    assert out["hidden_after"] == 0
    assert "Revoked" in str(out["row_state"]) and out["other_untouched"] == 1
