# ruff: noqa: F811
"""Review names what else waits for you, below its list, as the phone does (UX-508).

Agents' messages and questions and sources that need attention wait on their own pages, each with
its own badge, and the phone's Review listed sources and due tasks the web's did not. Review now
holds only the agents' changes on both surfaces and links to the rest under the list.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _counts(agents: int, sources: int) -> Any:
    def answer(route: Any) -> None:
        body = route.fetch().json()
        body.update(agents=agents, sources_attention=sources)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    return answer


def _review_page(seeded: Seeded, agents: int, sources: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route("**/api/ui/nav/counts*", _counts(agents, sources))
        page.goto(f"{seeded.base_url}/review")
        expect(page.locator("#list .empty, #list [data-change]").first).to_be_visible()
        page.wait_for_function("() => document.querySelector('#list-foot') !== null")
        page.wait_for_timeout(300)
        box = page.locator("#also-waiting")
        out = {
            "shown": box.is_visible(),
            "links": [(a.inner_text(), a.get_attribute("href")) for a in box.locator("a").all()],
            # Below the list, never above it.
            "below": page.evaluate(
                "() => { const b = document.getElementById('also-waiting');"
                " const l = document.getElementById('list');"
                " return !!b &&"
                " !!(l.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING); }"
            ),
        }
        browser.close()
    return out


async def test_review_links_what_waits_in_agents_and_sources(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _review_page(seeded, 2, 1))
    assert out["shown"] and out["below"], out
    assert out["links"] == [
        ("2 agent messages or questions in Agents", "/agents"),
        ("1 source needs attention in Sources", "/sources"),
    ], out


async def test_nothing_waiting_elsewhere_draws_no_section(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _review_page(seeded, 0, 0))
    assert not out["shown"], out
