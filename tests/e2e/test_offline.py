# ruff: noqa: E501, F811
"""Offline in a real browser: write controls pause with a reason, failures read plainly with Retry.

Scenario ids (S01...) match claudedocs/design/A04-offline-and-one-error-rule.md.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._item_routes import ITEM_EDITS, only_edits  # noqa: E402
from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e


def _offline_flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        page.goto(f"{seeded.base_url}/today")
        row = page.locator("#act .row", has_text="Offline S01").first
        expect(row).to_be_visible()
        complete = row.get_by_role("button", name="Complete")
        out["enabled_online"] = complete.is_enabled()
        ctx.set_offline(True)  # S02: controls pause at once
        expect(complete).to_be_disabled(timeout=15000)
        out["why"] = complete.get_attribute("title")
        out["aria"] = complete.get_attribute("aria-disabled")
        out["link_works"] = row.get_by_role("link", name="Offline S01").is_enabled()
        page.evaluate(
            "document.getElementById('act').insertAdjacentHTML('beforeend', '<button data-act=\"done\" id=\"late\">Late</button>')"
        )  # S03
        expect(page.locator("#late")).to_be_disabled(timeout=15000)
        ctx.set_offline(False)
        expect(complete).to_be_enabled(timeout=15000)
        out["title_after"] = complete.get_attribute("title")
        out["late_after"] = page.locator("#late").is_enabled()
        browser.close()
    return out


async def test_s01_s02_s03_write_controls_pause_offline_and_come_back(seeded: Seeded) -> None:
    await seeded.svc.add_item(
        title="Offline S01", is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _offline_flow(seeded))
    assert out["enabled_online"] is True
    assert "offline" in out["why"].lower() and out["aria"] == "true"
    assert out["link_works"] is True
    assert out["title_after"] is None and out["late_after"] is True


def _failures(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        state = {"calls": 0}

        def handler(route: Any) -> None:
            if route.request.method in ("PATCH", "POST"):
                state["calls"] += 1
                if state["calls"] == 1:
                    route.abort()  # S06: connection dropped
                    return
                if state["calls"] == 2:
                    route.fulfill(status=500, content_type="application/json", body="{}")  # S07
                    return
            route.continue_()

        page.goto(f"{seeded.base_url}/today")
        row = page.locator("#act .row", has_text="Fail S06").first
        expect(row).to_be_visible()
        page.route(ITEM_EDITS, handler)
        row.get_by_role("button", name="Complete").click()
        toast = page.locator(".toast.show").last
        expect(toast).to_contain_text("Can't reach the server")
        out["first"] = toast.inner_text()
        toast.get_by_role("button", name="Retry").click()
        expect(page.locator(".toast.show", has_text="The server had a problem")).to_be_visible()
        page.locator(".toast.show", has_text="The server had a problem").get_by_role(
            "button", name="Retry"
        ).click()
        expect(page.locator(".toast.show", has_text="Completed")).to_be_visible()
        out["calls"] = state["calls"]
        out["done"] = page.evaluate(
            "async (id) => (await (await fetch('/api/v1/items/' + id + '/view')).json()).item.done",
            item_id,
        )
        browser.close()
    return out


async def test_s06_s07_failures_read_plainly_and_retry_until_it_works(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(
        title="Fail S06", is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _failures(seeded, str(item.id)))
    assert "Failed to fetch" not in out["first"]
    assert out["calls"] == 3 and out["done"] is True


def _item_page(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("[data-do=done]").wait_for()
        page.route(
            ITEM_EDITS,
            only_edits(lambda r: r.fulfill(status=500, content_type="application/json", body="{}")),
        )
        page.locator("[data-do=done]").click()
        expect(page.locator(".toast.show", has_text="The server had a problem")).to_be_visible()
        out["inline"] = page.locator("#err").inner_text()
        out["retry"] = page.locator(".toast.show .btn", has_text="Retry").count()
        browser.close()
    return out


async def test_s09_a_failed_item_page_action_is_a_toast_not_the_inline_line(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Item S09", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _item_page(seeded, str(item.id)))
    assert out["inline"] == "" and out["retry"] == 1


def _other_reason(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        page.goto(f"{seeded.base_url}/today")
        page.evaluate(
            'document.body.insertAdjacentHTML(\'beforeend\', \'<button data-act="x" id="busy" disabled title="busy">B</button><button data-act="y" id="free">F</button>\')'
        )
        ctx.set_offline(True)
        expect(page.locator("#free")).to_be_disabled()
        ctx.set_offline(False)
        expect(page.locator("#free")).to_be_enabled()
        out["busy_still_disabled"] = page.locator("#busy").is_disabled()
        out["busy_title"] = page.locator("#busy").get_attribute("title")
        browser.close()
    return out


async def test_s04_a_control_disabled_for_another_reason_stays_disabled(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _other_reason(seeded))
    assert out == {"busy_still_disabled": True, "busy_title": "busy"}


def _timeout_flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        row = page.locator("#act .row", has_text="Hang A6").first
        expect(row).to_be_visible()
        page.evaluate("NM.API_TIMING = { slow: 300, abort: 1500 }")
        stuck: list[Any] = []
        page.route(ITEM_EDITS, only_edits(lambda route: stuck.append(route)))  # never answered
        row.get_by_role("button", name="Complete").click()
        expect(page.locator("#nm-slow")).to_have_text("Still working…")  # A6: slow note
        toast = page.locator(".toast.show", has_text="taking too long")
        expect(toast).to_be_visible()  # abort after the limit
        out["slow_gone"] = page.locator("#nm-slow").count()
        page.unroute(ITEM_EDITS)
        toast.get_by_role("button", name="Retry").click()
        expect(page.locator(".toast.show", has_text="Completed")).to_be_visible()
        out["done"] = page.evaluate(
            "async (id) => (await (await fetch('/api/v1/items/' + id + '/view')).json()).item.done",
            item_id,
        )
        browser.close()
    return out


async def test_a6_a_hanging_request_shows_still_working_then_aborts_with_retry(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(
        title="Hang A6", is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _timeout_flow(seeded, str(item.id)))
    assert out == {"slow_gone": 0, "done": True}


def _conflict_on_title(seeded: Seeded, item_id: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("#title:not([disabled])").wait_for()
        page.route(
            "**/api/v1/items/*",
            lambda r: (
                r.fulfill(status=409, content_type="application/json", body="{}")
                if r.request.method == "PATCH"
                else r.continue_()
            ),
        )
        page.locator("#title").fill("Edited S08")
        page.locator("#title").blur()
        expect(page.locator("#err")).to_contain_text("Someone changed this item")
        shown = page.locator("#err").inner_text()
        browser.close()
    return shown


async def test_s08_a_conflict_on_a_field_edit_stays_inline(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Item S08", is_task=True)
    shown = await asyncio.to_thread(
        _in_browser_thread, lambda: _conflict_on_title(seeded, str(item.id))
    )
    assert "Someone changed this item" in shown


def _read_controls_offline(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#filter").wait_for()
        ctx.set_offline(True)
        page.locator("#filter").fill("Offline S10")
        out["filter_value"] = page.locator("#filter").input_value()
        out["filter_enabled"] = page.locator("#filter").is_enabled()
        out["nav_links_enabled"] = all(
            link.get_attribute("aria-disabled") != "true" for link in page.locator("nav a").all()
        )
        browser.close()
    return out


async def test_s10_filters_and_links_stay_usable_offline(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Offline S10", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _read_controls_offline(seeded))
    assert out["filter_enabled"] and out["filter_value"] == "Offline S10"
    assert out["nav_links_enabled"]
