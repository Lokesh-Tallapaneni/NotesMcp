# ruff: noqa: E501, F811
"""Switching to Upcoming costs as few round trips as it can: the server's zone is in the page, the tasks
arrive with their statuses, and nothing waits on nav/counts."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _seed(seeded: Seeded) -> None:
    soon = datetime.now(UTC) + timedelta(days=3)
    await seeded.svc.add_item(title="Soon one", is_task=True, due_at=soon)
    await seeded.svc.add_item(title="Soon two", is_task=True, due_at=soon + timedelta(days=1))
    await seeded.svc.add_item(
        title="Late one", is_task=True, due_at=datetime.now(UTC) - timedelta(days=3)
    )
    # Overdue for months: outside the calendar window, so only the overdue list carries its status.
    await seeded.svc.add_item(
        title="Very late one", is_task=True, due_at=datetime.now(UTC) - timedelta(days=100)
    )


def _requests(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        calls: list[str] = []
        page.on(
            "request",
            lambda r: (
                calls.append(re.split(r"/api/(?:v1|ui)", r.url)[-1].split("?")[0])
                if re.search(r"/api/(?:v1|ui)/", r.url)
                else None
            ),
        )
        page.goto(f"{seeded.base_url}/upcoming")
        page.wait_for_selector(".cal-chip")
        page.wait_for_timeout(500)
        out = {
            "calls": calls,
            "chips": page.locator(".cal-chip").count(),
            "overdue_marked": page.evaluate("() => document.body.innerText.includes('Late one')"),
        }
        browser.close()
    return out


async def test_upcoming_asks_for_the_counts_once_and_never_for_statuses(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _requests(seeded))
    assert out["calls"].count("/nav/counts") == 1, out["calls"]
    # Three lists and no fourth read by ids for statuses: the rows carry them.
    assert out["calls"].count("/queries/find-items") == 3, out["calls"]
    assert out["chips"] >= 2 and out["overdue_marked"], out


def _does_not_wait_for_counts(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        held = {"seconds": 1.5}

        def slow_counts(route: Any) -> None:
            page.wait_for_timeout(int(held["seconds"] * 1000))
            route.continue_()

        page.route("**/api/ui/nav/counts", slow_counts)
        started = time.perf_counter()
        page.goto(f"{seeded.base_url}/upcoming")
        page.wait_for_selector(".cal-chip", timeout=10000)
        shown_after = time.perf_counter() - started
        browser.close()
    return {"shown_after": shown_after, "counts_held": held["seconds"]}


async def test_the_task_list_does_not_wait_for_a_slow_nav_counts(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _does_not_wait_for_counts(seeded))
    assert out["shown_after"] < out["counts_held"], out


def _statuses_shown(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/upcoming")
        page.wait_for_selector(".cal-chip")
        # In the first days of a month "three days ago" is in the previous month's grid.
        if page.locator(".cal-chip.over").count() == 0:
            page.locator("[data-cal-step='-1']").click()
            page.wait_for_selector(".cal-chip.over")
        # read at once: with the statuses in the list there is no second render to wait for
        out = {
            "overdue_count": page.locator(".cal-chip.over").count(),
            "late_text": page.evaluate("() => document.body.innerText.includes('Late one')"),
        }
        browser.close()
    return out


async def test_the_overdue_task_is_marked_from_the_statuses_that_came_with_the_list(
    seeded: Seeded,
) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _statuses_shown(seeded))
    assert out["late_text"] is True and out["overdue_count"] >= 1, out


def _item_page_history_start(seeded: Seeded, item_id: str) -> dict[str, float]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        stamps: dict[str, float] = {}

        def slow_view(route: Any) -> None:
            page.wait_for_timeout(1200)
            stamps["view_released"] = time.perf_counter()
            route.continue_()

        page.route("**/api/ui/items/*/view", slow_view)
        page.on(
            "request",
            lambda r: (
                stamps.setdefault("history", time.perf_counter())
                if "/changes?item_id=" in r.url
                else None
            ),
        )
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.wait_for_selector("#title", timeout=10000)
        page.wait_for_timeout(300)
        browser.close()
    return stamps


async def test_the_item_page_asks_for_its_history_while_the_view_is_loading(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="History parallel", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _item_page_history_start(seeded, str(item.id))
    )
    assert out["history"] < out["view_released"], out


def _undated_request(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        sizes: list[int] = []

        def note(response: Any) -> None:
            if "has_due=false" in response.url:
                sizes.append(len(response.json()["items"]))

        page.on("response", note)
        page.goto(f"{seeded.base_url}/upcoming")
        page.wait_for_selector(".cal-chip")
        page.wait_for_timeout(500)
        everything = page.request.get(
            f"{seeded.base_url}/api/v1/queries/find-items?is_task=true&done=false&has_due=false&limit=500&compact=true"
        ).json()["items"]
        out = {
            "sizes": sizes,
            "sub": page.locator("#sub").inner_text(),
            "expected": len(everything),
        }
        browser.close()
    return out


async def test_upcoming_counts_undated_tasks_without_downloading_them(seeded: Seeded) -> None:
    await _seed(seeded)
    for n in range(25):
        await seeded.svc.add_item(title=f"undated {n}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _undated_request(seeded))
    assert out["sizes"] and max(out["sizes"]) <= 1, out
    assert out["expected"] >= 25 and f"{out['expected']} more have none" in out["sub"], out


def _next_days_after_paging(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/upcoming")
        page.wait_for_selector(".cal-chip")
        start = page.locator("aside.panel").inner_text()
        for _ in range(2):
            page.locator("[data-cal-step='1']").click()
            page.wait_for_timeout(500)
        out = {"start": start, "later": page.locator("aside.panel").inner_text()}
        browser.close()
    return out


async def test_next_14_days_means_the_next_14_days_whichever_month_is_shown(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _next_days_after_paging(seeded))
    assert "Soon one" in out["start"] and "Soon two" in out["start"], out
    assert "Soon one" in out["later"] and "Soon two" in out["later"], out
