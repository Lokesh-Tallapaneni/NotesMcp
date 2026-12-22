"""A server with a note and no tasks: Today, Upcoming and Review draw no empty sections (B-B7)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.web.app import create_app
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch
from tests.web.conftest import _build_aggregator

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e


@pytest.fixture
async def notes_only() -> AsyncIterator[str]:
    svc = await _build_aggregator()
    await svc.add_item(title="Meeting notes", is_task=False)
    async with LiveServer(create_app(service=svc)) as server:
        yield f"http://{server.authority}"


def _visible(page: Any, selector: str) -> int:
    return int(
        page.evaluate(
            "s => [...document.querySelectorAll(s)].filter(e => e.offsetParent !== null).length",
            selector,
        )
    )


def _pages(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/today")
        expect(page.locator("#act .empty")).to_be_visible()
        out["today_empty"] = page.locator("#act .empty").inner_text()
        out["today_act_heading"] = _visible(page, "#h-act")
        out["today_act_count"] = page.locator("#act-n").inner_text()
        out["today_close_day"] = _visible(page, "#close-day")
        page.goto(f"{base}/upcoming")
        expect(page.locator("#cal .cal-grid, #cal .empty").first).to_be_visible()
        out["upcoming_next"] = page.locator("#cal h2", has_text="Next 14 days").count()
        out["upcoming_sub"] = page.locator("#sub").inner_text()
        page.goto(f"{base}/review")
        expect(page.locator(".empty", has_text="Nothing to review")).to_be_visible()
        out["review_sub"] = page.locator("#sub").inner_text()
        out["review_sentences"] = page.get_by_text("Nothing to review").count()
        browser.close()
    return out


async def test_pages_with_no_tasks_draw_no_empty_sections(notes_only: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _pages(notes_only))
    assert out["today_act_heading"] == 0 and out["today_act_count"] == "", out
    assert "fresh workspace" not in out["today_empty"].lower(), out
    # The note counts as created in the 14-day chart, so that disclosure has something to show.
    assert out["today_close_day"] == 1, out
    assert out["upcoming_next"] == 0 and "0 more have none" not in out["upcoming_sub"], out
    assert out["review_sentences"] == 1 and out["review_sub"] == "", out


def _records(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/records")
        expect(page.locator(".empty", has_text="No record types yet")).to_be_visible()
        out = {
            "sub": page.locator("#sub").inner_text(),
            "new_type": page.locator("#new-type").count(),
            "picker": page.locator("#new-type-project").count(),
            "start": page.locator(".empty a").get_attribute("href"),
        }
        browser.close()
    return out


async def test_records_with_no_types_shows_one_empty_state(notes_only: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _records(notes_only))
    assert out["sub"] == "", out
    # With no project there is nowhere to put a type: no button that leads to a 404 (C-B17).
    assert out["new_type"] == 0 and out["picker"] == 0 and out["start"] == "/projects", out


def _upcoming_agenda(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{base}/upcoming")
        empty = page.locator("#cal .empty")
        expect(empty).to_be_visible()
        out["title"] = empty.locator(".empty-title").inner_text()
        empty.get_by_role("button", name="Add a task").click()
        dialog = page.locator("dialog[open]")
        expect(dialog).to_be_visible()
        out["as_task"] = dialog.evaluate("d => d.querySelector('form').elements.kind.value")
        browser.close()
    return out


async def test_an_empty_upcoming_says_how_to_fill_it_and_offers_add_a_task(
    notes_only: str,
) -> None:
    # The same words as Android's Upcoming (upcoming_empty, upcoming_empty_body, empty_add_task).
    out = await asyncio.to_thread(_in_browser_thread, lambda: _upcoming_agenda(notes_only))
    assert out == {"title": "Nothing scheduled", "as_task": "task"}, out
