# ruff: noqa: F811
"""``[[Title#Heading]]`` opens the note at that heading, though the body arrives after the page."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

_ADD = "async ([title, body]) => (await NM.server.items.create({title, body, is_task: false})).id"
_TOP = "document.getElementById('h-scope').getBoundingClientRect().top"


def _heading_top(seeded: Seeded) -> float:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1000, "height": 700}).new_page()
        page.goto(f"{seeded.base_url}/notes")
        page.wait_for_function("() => window.NM && NM.server")
        long_body = "line\n\n" * 80 + "## Scope\n\n" + "more\n\n" * 80
        page.evaluate(_ADD, ["Long plan", long_body])
        source = page.evaluate(_ADD, ["Pointer", "see [[Long plan#Scope]]"])
        page.goto(f"{seeded.base_url}/item/{source}")
        page.locator("#body-view a.wikilink").click()
        page.wait_for_selector("#h-scope", state="attached")
        page.wait_for_function(f"() => {_TOP} < 350")
        top = float(page.evaluate(_TOP))
        browser.close()
        return top


async def test_a_heading_link_lands_on_its_heading(seeded: Seeded) -> None:
    top = await asyncio.to_thread(_in_browser_thread, lambda: _heading_top(seeded))
    assert 0 <= top < 350
