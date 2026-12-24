# ruff: noqa: F811, RUF001
"""E9 in a browser: the Today capture box shows what it understood as you type (design E09)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector("#capture-input")
        box = page.locator("#capture-input")
        expect(page.locator("#act .empty")).to_be_visible()  # Today is drawn, not its skeleton
        before = page.locator("#act").bounding_box()
        box.fill("Call Sam fri #payments !high every week")
        chips = page.locator("#capture-chips .chip")
        expect(chips).to_have_count(4)
        out["chips"] = [c.inner_text() for c in chips.all()]
        after = page.locator("#act").bounding_box()
        out["no_shift"] = before == after
        # keep #payments as plain text
        page.get_by_role("button", name="Undo tag payments").click()
        expect(chips).to_have_count(3)
        out["after_undo"] = [c.inner_text() for c in chips.all()]
        with page.expect_response(
            lambda r: r.url.endswith("/api/v1/items") and r.request.method == "POST"
        ) as made:
            box.press("Enter")
        out["created"] = made.value.json()
        expect(page.locator("#capture-chips")).to_be_hidden()
        out["box_after"] = box.input_value()
        # typing plain words shows nothing; clearing hides the strip
        box.fill("just a thought")
        out["plain_hidden"] = page.locator("#capture-chips").is_hidden()
        box.fill("Pay rent tomorrow !9am")
        expect(page.locator("#capture-chips .chip", has_text="Due")).to_be_visible()
        out["time_chip"] = page.locator("#capture-chips .chip", has_text="Due").inner_text()
        box.fill("")
        out["cleared_hidden"] = page.locator("#capture-chips").is_hidden()
        browser.close()
    return out


async def test_s01_chips_appear_while_typing_and_can_be_undone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert any(c.startswith("Repeats every week") for c in out["chips"]) and any(
        c.startswith("Due") for c in out["chips"]
    )
    assert "Tag payments ×" in out["chips"] and "Priority high ×" in out["chips"]
    assert out["no_shift"] is True
    assert not any("payments" in c for c in out["after_undo"])
    created = out["created"]
    assert created["title"] == "Call Sam #payments" and created["due_at"]
    assert created["tag_ids"] == [] and out["box_after"] == ""
    assert out["plain_hidden"] is True and out["cleared_hidden"] is True
    assert "×" in out["time_chip"] and (":" in out["time_chip"] or "AM" in out["time_chip"].upper())


def _undo_day_and_time(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        box = page.locator("#capture-input")
        box.fill("Call Sam tomorrow 16:00")
        due = page.locator("#capture-chips .chip", has_text="Due")
        expect(due).to_be_visible()
        due.click()
        expect(due).to_have_count(0)
        with page.expect_response(
            lambda r: r.url.endswith("/api/v1/items") and r.request.method == "POST"
        ) as made:
            box.press("Enter")
        created: dict[str, Any] = made.value.json()
        browser.close()
    return created


async def test_undoing_a_day_and_time_due_chip_keeps_both_as_words(seeded: Seeded) -> None:
    created = await asyncio.to_thread(_in_browser_thread, lambda: _undo_day_and_time(seeded))
    # The 16:00 used to be read again on its own, as a due time today.
    assert created["title"] == "Call Sam tomorrow 16:00"
    assert created.get("due_at") is None


def _typing_costs(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        box = page.locator("#capture-input")
        box.wait_for()
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "/dates/parse" in r.url else None)
        box.press_sequentially("Call Sam tomorrow about the rent and the keys", delay=30)
        expect(page.locator("#capture-chips .chip", has_text="Due")).to_be_visible()
        page.wait_for_timeout(400)
        parses = len(asked)
        browser.close()
        return {"parses": parses}


async def test_typing_past_a_date_word_asks_the_server_once(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _typing_costs(seeded))
    # Every key used to ask /dates/parse once "tomorrow" was in the box: about thirty requests.
    assert 1 <= out["parses"] <= 3, out
