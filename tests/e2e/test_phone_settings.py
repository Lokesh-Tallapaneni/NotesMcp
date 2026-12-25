# ruff: noqa: E501, F811
"""Phone layout of the settings pages and the connect wizard, from the UI scan."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked  # noqa: E402,F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

PHONE = {"width": 390, "height": 844}


def _visit(server: Server, path: str, probe: str, wait: str) -> Any:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
        page.goto(f"{server.base_url}/settings/login?next={path}")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_load_state("networkidle")
        page.wait_for_selector(wait)
        page.wait_for_timeout(400)
        out = page.evaluate(probe)
        browser.close()
    return out


async def _run(server: Server, path: str, probe: str, wait: str) -> Any:
    return await asyncio.to_thread(_in_browser_thread, lambda: _visit(server, path, probe, wait))


# The hand-written MCP config sits in Advanced: open it, then measure (a comma expression keeps one value).
OPEN_ADVANCED = "(document.getElementById('mcp-advanced').open = true), "
HEIGHT_OF_LINK = "(text) => { const a = [...document.querySelectorAll('a')].find(x => x.textContent.trim() === text); return a ? Math.round(a.getBoundingClientRect().height) : null; }"


async def test_s01_create_a_key_link_is_24px_tall(locked: Server) -> None:
    out = await _run(
        locked,
        "/settings?tab=mcp",
        OPEN_ADVANCED + "(" + HEIGHT_OF_LINK + ")('Create a key')",
        "#mcp-advanced",
    )
    assert out is not None and out >= 24


async def test_s02_connect_breadcrumb_is_24px_tall(locked: Server) -> None:
    out = await _run(
        locked,
        "/settings/connect",
        "(() => { const a = document.querySelector('.page-head a[href=\"/sources\"]'); return a ? Math.round(a.getBoundingClientRect().height) : null; })()",
        ".stepper",
    )
    assert out is not None and out >= 24


async def test_s03_connect_steps_stay_on_one_line(locked: Server) -> None:
    out = await _run(
        locked,
        "/settings/connect",
        "(() => { const tops = new Set([...document.querySelectorAll('.stepper li')].map(li => Math.round(li.getBoundingClientRect().top))); return tops.size; })()",
        ".stepper",
    )
    assert out == 1


async def test_s04_connect_steps_keep_every_name_for_screen_readers(locked: Server) -> None:
    out = await _run(
        locked,
        "/settings/connect",
        "[...document.querySelectorAll('.stepper li')].map(li => li.textContent.replace(/[0-9✓]/g, '').trim())",
        ".stepper",
    )
    assert out == ["Choose", "Sign in", "Check", "First sync"]


async def test_s05_config_snippet_scrolls_inside_its_box(locked: Server) -> None:
    out = await _run(
        locked,
        "/settings?tab=mcp",
        OPEN_ADVANCED
        + "(() => { const p = document.getElementById('mcp-json'); return [getComputedStyle(p).overflowX, p.getBoundingClientRect().right <= innerWidth]; })()",
        "#mcp-advanced",
    )
    assert out[0] in ("auto", "scroll") and out[1] is True


async def test_s06_radios_sit_inside_a_label_with_a_24px_hit_area(locked: Server) -> None:
    out = await _run(
        locked,
        "/settings?tab=signin",
        "[...document.querySelectorAll('input[type=radio], input[type=checkbox]')].filter(i => i.offsetParent && i.getBoundingClientRect().width < 24).map(i => { const l = i.labels[0] || i.closest('label'); return [i.name + ':' + i.type + ':' + i.id, l ? Math.round(l.getBoundingClientRect().height) : 0]; })",
        "input[name=gate]",
    )
    assert out and all(h >= 24 for _, h in out), out


def _phone_list(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        rows = page.get_by_role("navigation", name="Settings sections").get_by_role("button")
        expect(rows).to_have_count(13)
        expect(page.locator("#tab-network .tab-value")).to_have_text("This computer")
        out["wraps"] = page.evaluate(
            "[...document.querySelectorAll('#tabs .tab')].some(t => t.getBoundingClientRect().height > 60)"
        )
        rows.filter(has_text="Agents").click()
        expect(page.locator("#at-once")).to_be_visible()
        out["list_gone"] = page.locator("#tabs").is_hidden()
        page.fill("#at-once", "7")
        page.go_back()
        expect(page.locator("#tab-agents")).to_be_focused()
        out["unsaved"] = page.locator("#tab-agents [aria-label='Unsaved changes']").count()
        page.locator("#tab-agents").click()
        expect(page.locator("#at-once")).to_have_value("7")
        page.get_by_role("link", name="‹ Settings").click()  # noqa: RUF001
        expect(rows.first).to_be_visible()
        # A link to one section has no list behind it in the history, and still leads back to the list.
        page.goto(f"{server.base_url}/settings?tab=data")
        page.get_by_role("link", name="‹ Settings").click()  # noqa: RUF001
        expect(rows.first).to_be_visible()
        out["path"] = page.evaluate("location.pathname + location.search")
        browser.close()
    return out


async def test_s07_settings_open_as_a_list_whose_rows_lead_to_each_section(locked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _phone_list(locked))
    assert out == {"wraps": False, "list_gone": True, "unsaved": 1, "path": "/settings"}
