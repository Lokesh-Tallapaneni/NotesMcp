"""Settings limits an agent key to some projects and actions, and edits those limits later."""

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
        page.get_by_role("button", name="New key").wait_for()
        page.evaluate(
            "NM.server.projects.create('Acme').then(p => NM.server.projects.create('Web', p.id))"
        )
        page.reload()
        page.get_by_role("button", name="New key").click()
        form = page.locator("#mint-form")
        form.wait_for()
        limits = form.locator("fieldset[data-limits]")
        form.get_by_text("Limit to some projects or actions").click()
        form.locator("input[name=kind][value=person]").check()
        out["hidden_for_person"] = limits.is_hidden()
        form.locator("input[name=kind][value=agent]").check()
        page.fill("#mint-form input[name=label]", "fenced-bot")
        limits.get_by_role("button", name="Add a project").click()
        limits.locator("[data-limit-project]").select_option(label="Acme › Web")  # noqa: RUF001
        limits.get_by_role("button", name="Read", exact=True).click()
        limits.get_by_label("Only some actions").check()
        out["read_locked"] = limits.locator("[data-limit-groups] input[value=read]").is_disabled()
        limits.get_by_label("Comments", exact=True).check()
        page.get_by_role("button", name="Create key").click()
        row = page.locator("tr", has_text="fenced-bot")
        row.wait_for()
        out["reach"] = row.locator("[data-key-reach]").inner_text()
        out["notice"] = page.locator("#fence-notice").inner_text()
        row.get_by_role("button", name="Actions for fenced-bot").click()
        page.get_by_role("menuitem", name="Edit limits").click()
        dialog = page.locator("#limits-dialog")
        dialog.wait_for()
        out["dialog_project"] = dialog.locator("[data-limit-project] option:checked").inner_text()
        dialog.get_by_label("Only some actions").uncheck()
        dialog.get_by_role("button", name="Save limits").click()
        page.locator(".toast", has_text="Limits saved: fenced-bot").wait_for()
        # The list is read again after the toast.
        sync_api.expect(row.locator("[data-key-reach]")).not_to_contain_text("action groups")
        out["reach_after"] = row.locator("[data-key-reach]").inner_text()
        browser.close()
    return out


async def test_key_fence_dialog(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(locked))
    assert out["hidden_for_person"] is True
    assert out["read_locked"] is True
    assert out["reach"] == "Acme › Web (read) · 2 action groups"  # noqa: RUF001
    assert str(out["notice"]).startswith("Fenced keys don't stop local agents")
    assert out["dialog_project"] == "Acme › Web"  # noqa: RUF001
    assert out["reach_after"] == "Acme › Web (read)"  # noqa: RUF001
