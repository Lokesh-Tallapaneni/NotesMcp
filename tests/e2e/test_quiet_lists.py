# ruff: noqa: F811
"""Quiet lists (web unslop): columns that say nothing are left out, an empty page says so once,
and keyboard hints are not offered where there is no keyboard."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}
WIDE = {"width": 1280, "height": 900}
HEADERS = "() => [...document.querySelectorAll('#list thead th')].map(t => t.innerText.trim())"


def _tag_columns(base: str) -> list[str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=WIDE).new_page()
        page.goto(f"{base}/tags")
        page.locator("#list tbody tr").first.wait_for()
        headers: list[str] = page.evaluate(HEADERS)
        underline = page.locator("#list tbody a.link").first.evaluate(
            "a => getComputedStyle(a).textDecorationLine"
        )
        browser.close()
    return [*headers, f"underline:{underline}"]


async def test_the_tags_table_drops_use_and_hides_done_until_something_is_done(
    seeded: Seeded,
) -> None:
    svc = seeded.svc
    first = await svc.add_item(title="Tagged one", is_task=True, tags=["alpha"])
    await svc.add_item(title="Tagged two", is_task=True, tags=["beta"])
    before = await asyncio.to_thread(_in_browser_thread, lambda: _tag_columns(seeded.base_url))
    assert before == ["Tag", "Open", "Overdue", "Notes", "", "underline:none"], before
    await svc.mark_done(first.id)
    after = await asyncio.to_thread(_in_browser_thread, lambda: _tag_columns(seeded.base_url))
    assert after[:5] == ["Tag", "Open", "Overdue", "Done", "Notes"], after


def _empty_archive(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=WIDE).new_page()
        page.goto(f"{base}/archive")
        expect(page.locator("#list .empty-title")).to_have_text("Nothing archived")
        out = {
            "sub": page.locator("#sub").inner_text(),
            "note_hidden": page.locator("#archive-note").is_hidden(),
            "empties": page.locator(".empty").count(),
            "nothing": page.get_by_text("Nothing archived").count(),
        }
        browser.close()
    return out


async def test_an_empty_archive_says_so_once(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _empty_archive(seeded.base_url))
    assert out == {"sub": "", "note_hidden": True, "empties": 1, "nothing": 1}, out


def _welcome_on_touch(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        ).new_page()
        page.goto(f"{base}/welcome")
        expect(page.locator("#sub")).to_contain_text(" of 3 done")
        out = {
            "touch": page.evaluate("matchMedia('(hover: none) and (pointer: coarse)').matches"),
            "steps": page.locator(".welcome-step").all_inner_texts(),
        }
        browser.close()
    return out


async def test_welcome_on_a_touch_screen_has_no_keyboard_step(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _welcome_on_touch(seeded.base_url))
    assert out["touch"] is True, out
    assert len(out["steps"]) == 3 and not any("Jump anywhere" in s for s in out["steps"]), out
    assert "Tap + on any list, or capture on Today" in out["steps"][0], out
    assert not any("Press C" in s for s in out["steps"]), out


def _inbox_keys(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=WIDE).new_page()
        page.goto(f"{base}/inbox")
        page.locator(".inbox-row").first.wait_for()
        toggle = page.locator("#keys-toggle")
        out: dict[str, Any] = {"expanded_before": toggle.get_attribute("aria-expanded")}
        toggle.click()
        out["expanded_after"] = toggle.get_attribute("aria-expanded")
        page.mouse.move(0, 0)  # away from the list, so only the pin can show the strip
        page.wait_for_function(
            "() => getComputedStyle(document.getElementById('inbox-keys')).opacity === '1'"
        )
        out["opacity_pinned"] = page.locator("#inbox-keys").evaluate(
            "e => getComputedStyle(e).opacity"
        )
        phone = browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        ).new_page()
        phone.goto(f"{base}/inbox")
        phone.locator(".inbox-row").first.wait_for()
        out["phone_strip_hidden"] = phone.locator("#inbox-keys").is_hidden()
        out["phone_toggle_hidden"] = phone.locator("#keys-toggle").is_hidden()
        browser.close()
    return out


async def test_the_inbox_key_strip_is_asked_for_and_never_shown_on_touch(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _inbox_keys(seeded.base_url))
    assert out["expanded_before"] == "false" and out["expanded_after"] == "true", out
    assert out["opacity_pinned"] == "1", out
    assert out["phone_strip_hidden"] and out["phone_toggle_hidden"], out
