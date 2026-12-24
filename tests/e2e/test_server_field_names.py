# ruff: noqa: F811
"""The pages read the server's one set of field names (paging, sources, task rows, events)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _fulfil(page: Any, pattern: str, body: dict[str, Any]) -> None:
    page.route(
        pattern,
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(body)
        ),
    )


def _sources_page(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        cards = [
            {"name": "github", "is_remote": True, "state": "not_configured", "items_total": 0},
            {
                "name": "notion",
                "is_remote": True,
                "state": "failing",
                "items_total": 3,
                "error": "boom",
            },
            {
                "name": "todoist",
                "is_remote": True,
                "state": "stale",
                "items_total": 2,
                "last_sync_age_secs": 7200,
            },
            {
                "name": "azure",
                "is_remote": True,
                "state": "ok",
                "items_total": 1,
                "last_sync_age_secs": 60,
            },
            {"name": "local", "is_remote": False, "state": "ok", "items_total": 4},
            {"name": "dropbox", "is_remote": True, "state": "never_synced", "items_total": 0},
        ]
        _fulfil(
            page,
            "**/api/v1/sources",
            {"items": cards, "next_cursor": None, "limit": len(cards), "total": len(cards)},
        )
        page.goto(f"{seeded.base_url}/sources")
        page.wait_for_selector(".source-row")
        out = {
            "rows": [r.inner_text() for r in page.locator(".source-row").all()],
            "offers": page.locator(".source-offers").inner_text(),
            "rules": page.locator(".source-rules").inner_text(),
            "banner": page.locator(".agent-note").inner_text(),
        }
        browser.close()
    return out


async def test_the_sources_page_reads_one_state_per_source(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sources_page(seeded))
    rows = out["rows"]
    assert "Connect" in out["offers"]
    assert "Sync failing" in rows[0] and "Reconnect" in rows[0]
    assert "Stale" in rows[1] and "Sync now" in rows[1]
    assert "Synced 1 min ago" in rows[2] and "Local" in rows[3]
    assert "Not synced yet" in rows[4] and "0 items" not in rows[4] and "Sync now" in rows[4]
    assert "They sync every" in out["rules"]
    assert "NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS" in out["rules"]
    assert "4 sources need you" in out["banner"], out["banner"]
    assert "has not synced yet" in out["banner"], out["banner"]


def _sidebar_sources(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        counts = page.request.get(f"{seeded.base_url}/api/ui/nav/counts").json()
        counts["sources"] = [
            {
                "name": "github",
                "state": "not_configured",
                "is_remote": True,
                "last_sync_age_secs": None,
            },
            {"name": "notion", "state": "ok", "is_remote": True, "last_sync_age_secs": 600},
            {"name": "local", "state": "ok", "is_remote": False, "last_sync_age_secs": None},
        ]
        _fulfil(page, "**/api/ui/nav/counts", counts)
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector("#side-sources .src-row")
        out = {
            "rows": [
                {"cls": r.get_attribute("class"), "text": r.inner_text()}
                for r in page.locator("#side-sources .src-row").all()
            ]
        }
        browser.close()
    return out


async def test_the_sidebar_reads_sources_by_the_shared_names(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sidebar_sources(seeded))
    # A provider never connected is set up from Sources; the sidebar lists the connected ones.
    notion, local = out["rows"]
    assert "10 min" in notion["text"], notion
    assert "live" in local["text"], local


def _activity_paging(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        seen: list[str] = []

        def feed(route: Any) -> None:
            seen.append(route.request.url)
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "items": [],
                        "names": {},
                        "limit": 50,
                        "next_cursor": "c50" if len(seen) == 1 else None,
                    }
                ),
            )

        page.route("**/api/v1/changes**", feed)
        page.goto(f"{seeded.base_url}/activity")
        page.wait_for_selector("#more-wrap:not([hidden])")
        out = {"visible": page.locator("#more-wrap").is_visible()}
        browser.close()
    return out


async def test_the_activity_feed_offers_more_while_the_server_sends_a_cursor(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _activity_paging(seeded))
    assert out["visible"]


def _task_rows(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        proj = page.locator(".group-head > span").first.inner_text()
        meta = page.locator(".task", has_text="Named row").locator(".meta").inner_text()
        browser.close()
    return {"proj": proj, "meta": meta}


async def test_task_rows_show_project_and_tags_from_the_shared_names(seeded: Seeded) -> None:
    home = await seeded.svc.create_project("Home base")
    await seeded.svc.add_item(
        title="Named row", is_task=True, project_id=home.id, tags=["bills", "rent"]
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _task_rows(seeded))
    assert out["proj"] == "Home base", out
    assert "#bills" in out["meta"] or "bills" in out["meta"], out
