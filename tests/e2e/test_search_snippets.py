# ruff: noqa: E501, F811
"""Search snippets are plain text and show where they were cut (review NOTES-11)."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

BODY = (
    "On call starts with the pager and a quick look at the open incidents before anything else happens today. "
    "See the [runbook](https://example.com/runbooks/platform), [dashboard](https://grafana.example.com/d/platform) "
    "and the escalation list, then escalate after fifteen minutes without an answer from the owning team on call."
)


def _snippet(seeded: Seeded) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/search?q=escalation")
        # The top result and the rows draw the snippet the same way.
        snippet = page.locator(".search-snippet").first
        expect(snippet).to_be_visible()
        text = snippet.inner_text()
        browser.close()
    return text


async def test_a_snippet_has_no_link_syntax_and_marks_its_cuts(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="On-call handbook", body=BODY, is_task=False)
    text = await asyncio.to_thread(_in_browser_thread, lambda: _snippet(seeded))
    assert "http" not in text and "](" not in text and "(" not in text, text
    assert text.startswith("…") and text.endswith("…"), text
