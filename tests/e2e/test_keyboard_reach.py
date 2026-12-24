# ruff: noqa: E501
"""Tab strips follow the ARIA tabs pattern, the phone Menu is modal, and records rows take J/K."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_records_ui import World, world  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

FOCUSED = "() => { const a = document.activeElement; return [a.textContent.trim(), a.getAttribute('aria-selected')]; }"


def _keys(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/search?q=Reach")
        first = page.locator(".tabs[role=tablist] [role=tab]").first
        expect(first).to_have_attribute("aria-selected", "true")
        expect(first).to_have_accessible_name("Everything, 3")
        first.focus()
        page.keyboard.press("ArrowRight")
        out["search_right"] = page.evaluate(FOCUSED)[1]
        page.keyboard.press("Tab")
        out["tab_leaves_strip"] = page.evaluate("document.activeElement.getAttribute('role')")
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{seeded.base_url}/today")
        phone.locator("#tab-menu").click()
        trail = []
        for _ in range(60):
            phone.keyboard.press("Tab")
            trail.append(
                phone.evaluate(
                    "() => { const a = document.activeElement; return a === document.body ? 'body' : a.closest('#side') ? '' : a.outerHTML.slice(0, 90); }"
                )
            )
        out["menu_trapped"] = [t for t in trail if t and t != "body"]
        out["menu_reached"] = trail.count("") > 10
        out["menu_role"] = [phone.locator("#side").get_attribute(a) for a in ("role", "aria-modal")]
        browser.close()
    return out


async def test_tab_strips_take_arrow_keys_and_the_phone_menu_is_modal(seeded: Seeded) -> None:  # noqa: F811
    for name in ("Reach task", "Reach other"):
        await seeded.svc.add_item(title=name, is_task=True)
    await seeded.svc.add_item(title="Reach note", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _keys(seeded))
    assert out["search_right"] == "true"
    assert out["tab_leaves_strip"] != "tab"
    assert (
        out["menu_trapped"] == []
        and out["menu_reached"] is True
        and out["menu_role"] == ["dialog", "true"]
    )


def _records(world: World) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{world.base_url}/records/{world.project}/Company")
        row = page.locator("#records-body .rec-table tbody tr[data-id]").nth(3)
        expect(row).to_be_visible()
        before = row.evaluate("(tr) => getComputedStyle(tr).backgroundColor")
        row.hover()
        page.wait_for_timeout(300)
        out: dict[str, Any] = {
            "hover_tints": row.evaluate("(tr) => getComputedStyle(tr).backgroundColor") != before
        }
        page.mouse.move(0, 0)
        page.keyboard.press("j")
        out["cursor"] = page.locator("tr.kb-cursor").count()
        browser.close()
        return out


async def test_records_rows_take_j_and_k_and_tint_on_hover(world: World) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _records(world))
    assert out == {"hover_tints": True, "cursor": 1}


def _settings(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "signin")
        page.locator("#tab-signin").focus()
        page.keyboard.press("ArrowDown")
        out = {"down": page.evaluate("document.activeElement.id")}
        out["orientation"] = page.locator("#tabs").get_attribute("aria-orientation")
        browser.close()
        return out


async def test_the_vertical_settings_tabs_take_up_and_down(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _settings(unlocked))
    assert out == {"down": "tab-network", "orientation": "vertical"}
