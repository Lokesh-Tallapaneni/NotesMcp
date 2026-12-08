# ruff: noqa: F811
"""Fixes from the independent UI review: sidebar, colour scheme, charts, dates, activity text."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e
H = {"X-Requested-With": "NotesMCP"}


def _sidebar_and_scheme(base: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for scheme in ("light", "dark"):
            page = browser.new_context(
                viewport={"width": 1280, "height": 800}, color_scheme=scheme
            ).new_page()
            page.goto(f"{base}/today")
            page.locator(".side .btn.primary").wait_for()
            out[f"{scheme}_scheme"] = page.evaluate(
                "getComputedStyle(document.documentElement).colorScheme"
            )
            if scheme == "light":
                heights = page.locator(".side .btn").evaluate_all(
                    "els => els.slice(0, 2).map(e => Math.round(e.getBoundingClientRect().height))"
                )
                out["top_buttons_height"] = heights
                out["nav_link_height"] = page.locator(".side .nav-link").first.evaluate(
                    "e => Math.round(e.getBoundingClientRect().height)"
                )
        browser.close()
    return out


async def test_sidebar_buttons_keep_their_size_and_the_scheme_follows_the_theme(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sidebar_and_scheme(seeded.base_url))
    assert out == {
        "light_scheme": "light",
        "top_buttons_height": [36, 36],
        "nav_link_height": 32,
        "dark_scheme": "dark",
    }


def _chart_scales(base: str) -> dict[str, float]:
    out: dict[str, float] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for path in ("today", "insights"):
            for width in (1280, 390):
                page = browser.new_context(viewport={"width": width, "height": 844}).new_page()
                page.goto(f"{base}/{path}")
                if path == "today":
                    page.locator("#more-today summary").click()
                page.locator("svg.chart").first.wait_for()
                page.wait_for_timeout(300)
                out[f"{path}@{width}"] = page.evaluate(
                    "(() => { const s = document.querySelector('svg.chart'); "
                    "return Math.round(s.getBoundingClientRect().width / "
                    "s.viewBox.baseVal.width * 100) / 100; })()"
                )
        browser.close()
    return out


async def test_chart_text_is_drawn_at_real_size_on_every_width(seeded: Seeded) -> None:
    scales = await asyncio.to_thread(_in_browser_thread, lambda: _chart_scales(seeded.base_url))
    assert all(0.98 <= s <= 1.02 for s in scales.values()), scales


def _dates(base: str) -> dict[str, str]:
    out: dict[str, str] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context().new_page()
        page.goto(f"{base}/today")
        page.locator("#act").wait_for()
        for label, days in (("today", 0), ("tomorrow", 1), ("in_three", 3), ("in_nine", 9)):
            iso = (datetime.now(UTC) + timedelta(days=days)).isoformat()
            out[label] = page.evaluate("iso => NM.day(iso)", iso)
        browser.close()
    return out


async def test_dates_within_a_week_show_the_weekday_and_the_date(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dates(seeded.base_url))
    assert out["today"] == "Today" and out["tomorrow"] == "Tomorrow"
    pattern = r"^[A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2}$"
    assert re.match(pattern, out["in_three"]) and re.match(pattern, out["in_nine"])


def _activity_text(base: str, item_id: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context().new_page()
        page.request.patch(f"{base}/api/v1/items/{item_id}", data={"due": "2031-05-06"}, headers=H)
        page.request.patch(f"{base}/api/v1/items/{item_id}", data={"archived": True}, headers=H)
        page.goto(f"{base}/activity")
        page.locator("#list .row").first.wait_for()
        text = page.locator("#list").inner_text()
        browser.close()
    return text


async def test_activity_shows_readable_field_changes_not_raw_values(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Readable history", is_task=True)
    text = await asyncio.to_thread(
        _in_browser_thread, lambda: _activity_text(seeded.base_url, str(item.id))
    )
    assert "Due set to Tue 6 May" in text
    assert "You archived Readable history" in text
    assert "T00:00:00" not in text and "+00:00" not in text and "archived false" not in text


async def _status_items(seeded: Seeded) -> dict[str, str]:
    svc = seeded.svc
    now = datetime.now(UTC)
    late = await svc.add_item(title="Late contract", is_task=True)
    await svc.set_due(late.id, now - timedelta(days=1))
    blocker = await svc.add_item(title="Sign-off pending", is_task=True)
    blocked = await svc.add_item(title="Waiting rollout", is_task=True)
    await svc.set_due(blocked.id, now + timedelta(days=1))
    await svc.add_dependency(blocker.id, blocked.id)
    note = await svc.add_item(
        title="Rollout notes",
        body="## Acceptance\n- [x] Rollout button appears\n- [ ] Merchant rollout check",
        is_task=False,
    )
    return {"late": str(late.id), "blocked": str(blocked.id), "note": str(note.id)}


def _surfaces(base: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/upcoming")
        late = page.locator(".cal-chip", has_text="Late contract").first
        late.wait_for()
        page.locator(".cal-chip.over .st-overdue").first.wait_for()
        out["chip_overdue"] = "over" in (late.get_attribute("class") or "")
        waiting = page.locator(".cal-chip", has_text="Waiting rollout").first
        waiting.wait_for()
        page.locator(".cal-chip.wait .st-waiting").first.wait_for()
        out["chip_waiting"] = "wait" in (waiting.get_attribute("class") or "")

        page.goto(f"{base}/search?q=rollout")
        page.locator("#list .row").first.wait_for()
        page.locator("#list .st-waiting").first.wait_for()
        out["search_waiting_icon"] = page.locator("#list .st-waiting").count() >= 1
        out["search_note_icon"] = page.locator("#list .st-note").count() >= 1
        snippets = page.locator("#list .meta").all_inner_texts()
        out["search_plain"] = not any("##" in s or "[x]" in s or "- [" in s for s in snippets)
        out["search_marks"] = page.locator("#list mark").count() >= 1
        # One healthy source is the default, so search does not name it (as the palette below).
        out["search_no_source_with_one"] = "Local notes" not in page.locator("#list").inner_text()

        page.goto(f"{base}/today")
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("Late")
        page.locator(".pal-row .st-overdue").first.wait_for()
        out["palette_overdue_icon"] = True
        # One source is the default, so the palette names none (E-B17).
        palette_text = page.locator("#palette-list").inner_text()
        out["palette_no_source_with_one"] = "Local notes" not in palette_text
        page.locator("#palette-input").fill("Rollout notes")
        page.locator(".pal-row .st-note").first.wait_for()
        page.locator("#palette-preview p").first.wait_for()
        preview = page.locator("#palette-preview").inner_text()
        out["palette_preview_plain"] = "##" not in preview and "[x]" not in preview
        browser.close()
    return out


async def test_status_icons_and_plain_text_show_on_calendar_search_and_palette(
    seeded: Seeded,
) -> None:
    await _status_items(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _surfaces(seeded.base_url))
    assert all(out.values()), out


def _map_icons(base: str) -> dict[str, int]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/map")
        page.locator("svg a rect").first.wait_for()
        out = {
            "nodes": page.locator("svg a rect").count(),
            "icons": page.locator("svg a svg.st").count(),
        }
        browser.close()
    return out


async def test_every_map_node_carries_its_status_icon(seeded: Seeded) -> None:
    await _status_items(seeded)
    counts = await asyncio.to_thread(_in_browser_thread, lambda: _map_icons(seeded.base_url))
    assert counts["nodes"] >= 2 and counts["icons"] == counts["nodes"]
