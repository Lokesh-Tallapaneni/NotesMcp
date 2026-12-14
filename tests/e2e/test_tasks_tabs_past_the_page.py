# ruff: noqa: F811
"""A Tasks tab shows its own tasks when the list is paged (B-B16).

The first page sorts undated tasks first. Filtering only the loaded rows made Overdue read
"Nothing matches" on an account with more tasks than one page, while its tab said 947.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import open_filter  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

COUNTS = {"all": 5, "overdue": 1, "today": 0, "waiting": 0, "nodue": 4}


def _row(n: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": f"t{n}",
        "title": f"Undated {n}",
        "status": "open",
        "days_overdue": 0,
        "due_at": None,
        "done": False,
        "assigned_to_me": False,
        "project_id": None,
        "project_name": None,
        "source": "local",
        "ref": "",
        "waiting_on": 0,
        "holds_up": 0,
        "tag_names": [],
        "priority": None,
        "updated_at": "2026-12-01T10:00:00+00:00",
        **extra,
    }


def _view(route: Any, asked: list[dict[str, list[str]]]) -> None:
    query = parse_qs(urlparse(route.request.url).query)
    asked.append(query)
    late = _row(
        9,
        title="Pay the late invoice",
        status="overdue",
        days_overdue=3,
        due_at="2026-11-01T09:00:00+00:00",
    )
    if query.get("tab") == ["overdue"]:
        items, total, cursor = [late], 1, None
    else:
        items, total, cursor = [_row(n, assigned_to_me=n == 1) for n in range(1, 4)], 5, "p2"
    body = {
        "items": items,
        "counts": {},
        "tab_counts": COUNTS,
        "done_total": 0,
        "total": total,
        "limit": 3,
        "next_cursor": cursor,
        "now": "2026-12-08T10:00:00+00:00",
    }
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    asked: list[dict[str, list[str]]] = []
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route("**/api/ui/tasks/view*", lambda route: _view(route, asked))
        page.goto(f"{seeded.base_url}/tasks")
        expect(page.locator(".task[data-id]").first).to_be_visible()
        page.locator('[data-tab="overdue"]').click()
        expect(page.locator("#list", has_text="Pay the late invoice")).to_be_visible()
        out["overdue_rows"] = page.locator(".task[data-id]").count()
        out["overdue_tab"] = page.locator('[data-tab="overdue"]').inner_text()
        out["no_filters_note"] = page.locator("#list", has_text="Filters cover").count()
        out["asked_overdue"] = any(q.get("tab") == ["overdue"] for q in asked)
        with page.expect_request(lambda r: "assignee=me" in r.url):
            open_filter(page).locator("#assigned-me").check()
        out["asked_mine"] = any(q.get("assignee") == ["me"] for q in asked)
        browser.close()
    return out


async def test_the_overdue_tab_asks_the_server_once_the_list_is_paged(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["asked_overdue"], out
    assert out["overdue_rows"] == 1, out
    assert "1" in out["overdue_tab"], out
    assert out["no_filters_note"] == 0, out
    assert out["asked_mine"], out


def _source_flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    asked: list[dict[str, list[str]]] = []

    def view(route: Any) -> None:
        query = parse_qs(urlparse(route.request.url).query)
        asked.append(query)
        if query.get("source") == ["github"]:
            items, total, cursor = [_row(7, title="Review the PR", source="github")], 1, None
        else:
            items, total, cursor = [_row(n) for n in range(1, 4)], 5, "p2"
        body = {
            "items": items,
            "counts": {},
            "tab_counts": {**COUNTS, "all": total},
            "done_total": 0,
            "total": total,
            "limit": 3,
            "next_cursor": cursor,
            "now": "2026-12-08T10:00:00+00:00",
        }
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route("**/api/ui/tasks/view*", view)
        page.goto(f"{seeded.base_url}/tasks")
        expect(page.locator(".task[data-id]").first).to_be_visible()
        page.evaluate("NM.sourceNames = ['github', 'local']")
        open_filter(page)
        with page.expect_request(lambda r: "source=github" in r.url):
            page.locator('#filter-pop [data-sheet-s="github"]').click()
        expect(page.locator("#list", has_text="Review the PR")).to_be_visible()
        out["rows"] = page.locator(".task[data-id]").count()
        out["nothing"] = page.locator("#list", has_text="Nothing matches").count()
        out["note"] = page.locator("#list", has_text="Filters cover").count()
        # The popover stays open after a pick.
        with page.expect_request(lambda r: "tasks/view" in r.url and "source=" not in r.url):
            page.locator('#filter-pop [data-sheet-s="all"]').click()
        expect(page.locator(".task[data-id]")).to_have_count(3)
        browser.close()
    return out


async def test_a_source_past_the_loaded_page_is_offered_and_asked_of_the_server(
    seeded: Seeded,
) -> None:
    # Every loaded row is local; the GitHub task is past the page, so only the server can find it.
    out = await asyncio.to_thread(_in_browser_thread, lambda: _source_flow(seeded))
    assert out["rows"] == 1, out
    assert out["nothing"] == 0, out
    assert out["note"] == 0, out
