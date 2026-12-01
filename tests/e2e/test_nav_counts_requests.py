# ruff: noqa: E501, F811
"""A page asks for /nav/counts once: the sidebar's request is shared, not repeated (frontend review, efficiency 8)."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

PAGES = [
    "/today",
    "/tasks",
    "/upcoming",
    "/inbox",
    "/review",
    "/welcome",
    "/notes",
    "/tags",
    "/search?q=spec",
    "/projects",
    "/tree",
    "/map",
    "/insights",
    "/activity",
    "/agents",
    "/sources",
    "/archive",
]


def _counts_requests(seeded: Seeded) -> dict[str, int]:
    out: dict[str, int] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        for path in [*PAGES, f"/item/{seeded.note_id}"]:
            page = context.new_page()
            calls: list[str] = []
            page.on(
                "request",
                lambda r, calls=calls: calls.append(r.url) if "/nav/counts" in r.url else None,
            )
            page.goto(seeded.base_url + path)
            page.wait_for_timeout(1500)
            out[path] = len(calls)
            page.close()
        browser.close()
    return out


async def test_a_page_asks_for_the_nav_counts_once(seeded: Seeded) -> None:
    counts = await asyncio.to_thread(_in_browser_thread, lambda: _counts_requests(seeded))
    assert {path: n for path, n in counts.items() if n > 1} == {}, counts
