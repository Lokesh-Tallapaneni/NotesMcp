# ruff: noqa: F811
"""E5 in a browser: the status circle completes; row actions show on hover or focus (E05)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, time, timedelta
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
        row = page.locator("#act .row", has_text="Circle one").first
        expect(row).to_be_visible()
        out["text_buttons"] = [b.inner_text() for b in row.locator("button").all()]
        snooze = row.get_by_role("button", name="Hide…")
        out["opacity_rest"] = snooze.evaluate("e => getComputedStyle(e.parentElement).opacity")
        row.hover()
        page.wait_for_timeout(250)
        out["opacity_hover"] = snooze.evaluate("e => getComputedStyle(e.parentElement).opacity")
        page.mouse.move(0, 0)
        page.wait_for_timeout(250)
        # keyboard: circle, title link, then the first action, which shows on focus
        row.get_by_role("button", name="Complete").focus()
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        page.wait_for_timeout(300)
        out["focused"] = page.evaluate("document.activeElement.textContent")
        out["opacity_focus"] = snooze.evaluate("e => getComputedStyle(e.parentElement).opacity")
        # complete with the circle, then Undo
        other = page.locator("#act .row", has_text="Circle two").first
        other.get_by_role("button", name="Complete").click()
        expect(page.locator(".toast.show", has_text="Undo")).to_be_visible()
        expect(page.locator("#act .row", has_text="Circle two")).to_have_count(0)
        out["gone"] = 0
        page.locator(".toast.show").get_by_role("button", name="Undo").click()
        expect(page.locator("#act .row", has_text="Circle two")).to_have_count(1)
        browser.close()
    return out


async def test_s01_circle_completes_and_snooze_appears_on_hover_or_focus(seeded: Seeded) -> None:
    for title in ("Circle one", "Circle two"):
        await seeded.svc.add_item(
            title=title, is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    # The circle has no text; an overdue task can move to a new day, or be hidden until one.
    assert out["text_buttons"] == ["", "Tomorrow", "Date…", "Hide…"]
    assert out["opacity_rest"] == "0" and out["opacity_hover"] == "1"
    assert out["focused"] == "Tomorrow" and out["opacity_focus"] == "1"
    assert out["gone"] == 0


def _keys(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        expect(page.locator("#act .row", has_text="Key one").first).to_be_visible()
        page.locator("body").press("j")
        out["focused"] = page.evaluate(
            "[document.activeElement.tagName, document.activeElement.className]"
        )
        out["toasts_after_j"] = page.locator(".toast.show").count()
        page.keyboard.press("x")
        toast = page.locator(".toast.show").last
        expect(toast).to_be_visible()
        out["toast"] = toast.inner_text()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#act .row", has_text="Key one")).to_have_count(1)
        page.locator("body").press("j")
        page.keyboard.press("Enter")
        page.wait_for_url("**/item/**")
        out["opened"] = True
        browser.close()
    return out


async def test_j_then_enter_opens_the_row_and_x_completes_it(seeded: Seeded) -> None:
    await seeded.svc.add_item(
        title="Key one", is_task=True, due_at=datetime.now(UTC) - timedelta(days=2)
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _keys(seeded))
    assert out["focused"] == ["A", "title"]
    assert out["toast"].startswith("Completed: Key one")
    assert out["opened"] is True


def _capture_and_more(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        expect(page.locator("#act .row").first).to_be_visible()
        page.locator("#capture-input").fill("Call the plumber today")
        page.locator("#capture-input").press("Enter")
        expect(page.locator(".toast.show").last).to_contain_text("Call the plumber")
        expect(page.locator("#act .row").first).to_contain_text("Call the plumber")
        out["first"] = page.locator("#act .row .title").first.inner_text()
        more = page.locator("#act-more")
        out["label"] = more.inner_text()
        promised = int(out["label"].split()[1])
        page.wait_for_timeout(400)  # a row pushed off by the capture fades out first
        before = page.locator("#act .row").count()
        more.click()
        expect(page.locator("#act-more")).to_have_count(0)
        out["added"] = page.locator("#act .row").count() - before
        out["promised"] = promised
        browser.close()
    return out


async def test_a_capture_shows_first_and_show_more_shows_all_it_says(seeded: Seeded) -> None:
    for index in range(20):
        await seeded.svc.add_item(
            title=f"Late {index:02d}",
            is_task=True,
            due_at=datetime.now(UTC) - timedelta(days=3 + index),
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _capture_and_more(seeded))
    assert out["first"] == "Call the plumber"
    assert out["added"] == out["promised"]


def _move(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        row = page.locator("#act .row", has_text="Late report").first
        expect(row).to_be_visible()
        out["planned_buttons"] = [
            b.inner_text()
            for b in page.locator(".row", has_text="On time").first.locator("button").all()
        ]
        row.hover()
        row.get_by_role("button", name="Tomorrow").click()
        toast = page.locator(".toast.show", has_text="Due tomorrow: Late report")
        expect(toast).to_be_visible()
        expect(page.locator("#act .row", has_text="Late report")).to_have_count(0)
        out["moved"] = page.evaluate(
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json()).item",
            item_id,
        )
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#act .row", has_text="Late report")).to_have_count(1)
        out["undone"] = page.evaluate(
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json()).item",
            item_id,
        )
        browser.close()
    return out


async def test_an_overdue_task_moves_to_tomorrow_keeping_its_time(seeded: Seeded) -> None:
    day = seeded.svc.local_day
    today = day.now().date()
    due = datetime.combine(today - timedelta(days=2), time(15, 30), tzinfo=day.zone)
    late = await seeded.svc.add_item(title="Late report", is_task=True, due_at=due)
    later = datetime.combine(today, time(23, 0), tzinfo=day.zone)
    await seeded.svc.add_item(title="On time", is_task=True, due_at=later)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _move(seeded, late.id))
    moved = datetime.fromisoformat(out["moved"]["due_at"]).astimezone(day.zone)
    assert (moved.date(), moved.time()) == (today + timedelta(days=1), time(15, 30))
    assert datetime.fromisoformat(out["undone"]["due_at"]) == due
    assert out["planned_buttons"] == ["", "Snooze"]  # a task that is not late is only snoozed
