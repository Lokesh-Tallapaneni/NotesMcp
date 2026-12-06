# ruff: noqa: F811
"""Review and Inbox reach past their first page (UI-006).

Both read only the first page (100 rows): Review said "100 changes are applied" while more waited,
and Inbox said "100+" with no way to see the rest.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _change(n: int) -> dict[str, Any]:
    return {
        "id": f"c{n}",
        "item_id": f"local:i{n}",
        "item_title": f"Change {n}",
        "source": "local",
        "is_task": True,
        "op": "set_title",
        "actor": "Agent",
        "actor_kind": "agent",
        "is_agent": True,
        "at": "2026-12-01T10:00:00+00:00",
        "diff": {"title": [f"Old {n}", f"Change {n}"]},
        "preview": None,
    }


def _task(n: int) -> dict[str, Any]:
    return {
        "id": f"local:t{n}",
        "title": f"Loose {n}",
        "source": "local",
        "status": "open",
        "created_at": "2026-12-01T10:00:00+00:00",
    }


INBOX_TOTAL = 101  # the Inbox reads 100 a page


def _json(route: Any, body: dict[str, Any]) -> None:
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def _review(route: Any) -> None:
    offset = int(parse_qs(urlparse(route.request.url).query).get("offset", ["0"])[0])
    if offset == 0:
        body = {"count": 3, "next_offset": 2, "changes": [_change(1), _change(2)], "names": {}}
    else:
        body = {"count": 3, "next_offset": None, "changes": [_change(3)], "names": {}}
    _json(route, body)


def _inbox(route: Any) -> None:
    """Like the server: a full page of ``limit`` rows while more wait, then the one left over."""
    query = parse_qs(urlparse(route.request.url).query)
    size, total = int(query["limit"][0]), INBOX_TOTAL
    if not query.get("cursor"):
        rows = [_task(n) for n in range(1, size + 1)]
        body = {"items": rows, "truncated": True, "next_cursor": "p2", "total": total}
    else:
        rows = [_task(n) for n in range(size + 1, total + 1)]
        body = {"items": rows, "truncated": False, "next_cursor": None, "total": total}
    _json(route, body)


def _pages(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route("**/api/v1/inbox/changes*", _review)
        page.goto(f"{seeded.base_url}/review")
        expect(page.locator("#list", has_text="Change 2")).to_be_visible()
        out["review_sub"] = page.locator("#sub").inner_text()
        page.get_by_role("button", name="Load more").click()
        expect(page.locator("#list", has_text="Change 3")).to_be_visible()
        out["review_more_after"] = page.locator("[data-load-more]").count()

        page.route("**/api/v1/queries/find-items*", _inbox)
        page.goto(f"{seeded.base_url}/inbox")
        expect(page.locator("#list", has_text="Loose 100")).to_be_visible()
        out["inbox_sub"] = page.locator("#sub").inner_text()
        page.get_by_role("button", name="Load more").click()
        expect(page.locator("#list", has_text="Loose 101")).to_be_visible()
        browser.close()
    return out


async def test_review_and_inbox_load_past_the_first_page(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _pages(seeded))
    assert out["review_sub"].startswith("3 changes"), out
    assert out["review_more_after"] == 0, out
    assert out["inbox_sub"].startswith(f"{INBOX_TOTAL} tasks"), out
