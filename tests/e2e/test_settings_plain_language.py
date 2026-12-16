# ruff: noqa: E501, F811
"""C7 in a browser: plain security wording, a readable key form, a helpful locked state, Empty archive (design C07)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked, unlocked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _sign_in(page: Any, server: Server, tab: str) -> None:
    page.goto(f"{server.base_url}/settings/login?next=/settings%3Ftab%3D{tab}")
    page.fill("input[name=passphrase]", PASSPHRASE)
    page.keyboard.press("Enter")
    page.wait_for_url(f"**/settings?tab={tab}")


def _access_and_keys(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "signin")
        form = page.locator("#access-form")
        expect(form).to_contain_text("Who can open NotesMCP?")
        out["lead_is_plain"] = (
            "Only people who are signed in" in form.inner_text()
            and "Anyone on this computer" in form.inner_text()
        )
        # The gate covers pages; keyless API and MCP calls from this computer stay open (D-B15).
        signed_in = form.locator("label", has=page.locator("input[value=signed-in]")).inner_text()
        out["promises_only_pages"] = (
            "Every page asks" in signed_in and "without a key" in signed_in
        ) and "Everything asks" not in signed_in
        out["jargon_collapsed"] = page.locator("#access-form details").get_attribute("open") is None
        form.get_by_label("Only people who are signed in").check()
        form.get_by_role("button", name="Save").click()
        # The choice is stored when the toast says so; a reload before that can beat the save.
        expect(page.get_by_text("Saved: who can open NotesMCP")).to_be_visible()
        page.reload()
        out["choice_kept"] = page.locator("input[name=gate][value=signed-in]").is_checked()
        page.get_by_role("tab", name="API keys").click()
        page.get_by_role("button", name="New key").click()
        expect(page.locator("#mint-form")).to_be_visible()
        out["expiry_options"] = page.locator(
            "#mint-form select[name=days] option"
        ).all_inner_texts()
        out["cards"] = page.locator("#mint-kind .kind-card").count()
        page.fill("#mint-form input[name=label]", "readable key")
        page.select_option("#mint-form select[name=days]", "30")
        page.get_by_role("button", name="Create key").click()
        row = page.locator("#pane tr", has_text="readable key")
        expect(row).to_be_visible()
        out["row"] = row.inner_text()
        browser.close()
    return out


async def test_s01_access_reads_in_plain_words_and_the_key_form_is_readable(
    unlocked: Server,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _access_and_keys(unlocked))
    assert out["lead_is_plain"] and out["jargon_collapsed"] and out["choice_kept"]
    assert out["promises_only_pages"]
    assert (
        out["expiry_options"] == ["Never", "In 30 days", "In 90 days", "In a year"]
        and out["cards"] == 2
    )
    assert "in 29 days" in out["row"] or "in 30 days" in out["row"]
    assert "AI tool" in out["row"] and "Never" in out["row"]


def _locked_text(server: Server) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "sources")
        expect(page.locator("#pane")).to_contain_text("locked")
        tab = page.locator("#pane").inner_text()
        tab_link = page.locator("#pane a", has_text="Master key").count()
        page.goto(f"{server.base_url}/settings/connect")
        expect(page.locator("#locked-note")).to_be_visible()
        wizard = page.locator("#locked-note").inner_text()
        steps = page.locator("#locked-note li").count()
        browser.close()
    return f"{tab}|{wizard}|links={tab_link}|steps={steps}"


async def test_s02_locked_credentials_explain_themselves_and_link_to_the_master_key(
    locked: Server,
) -> None:
    text = await asyncio.to_thread(_in_browser_thread, lambda: _locked_text(locked))
    assert text.count("Restart NotesMCP") == 1 and "restart NotesMCP" in text
    assert "links=1" in text and "steps=4" in text


def _archive(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/archive")
        expect(page.locator("#list .empty")).to_be_visible()
        out["button_shown"] = page.locator("#empty-archive").is_visible()
        out["search_shown"] = page.locator("#filter").is_visible()
        browser.close()
    return out


async def test_s03_an_empty_archive_shows_only_its_empty_state(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive(seeded))
    assert out == {"button_shown": False, "search_shown": False}


def _archive_with_item(seeded: Seeded) -> bool:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/archive")
        page.wait_for_selector("#empty-archive")
        page.wait_for_selector("#list tr, #list .row")
        enabled = page.locator("#empty-archive").is_enabled()
        browser.close()
    return enabled


async def test_s03_empty_archive_is_on_when_something_is_archived(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Old thing", is_task=True)
    await seeded.svc.archive_item(item.id)
    assert await asyncio.to_thread(_in_browser_thread, lambda: _archive_with_item(seeded))
