# ruff: noqa: E501, F811
"""Linked from, Links to and Mentioned in clamp long titles like the other side lists (review NOTES-06)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

LONG = "PLA-1000 Platform handbook section on the escalation path for very long incident reviews and what each on-call engineer should check first"

MEASURE = """(host) => {
  const row = document.querySelector('#' + host + ' .rel');
  const title = row.querySelector('.rel-title') || row.querySelector('a');
  const pill = row.querySelector('.pill');
  const line = parseFloat(getComputedStyle(title).lineHeight) || 20;
  return {
    title_lines: Math.round(title.getBoundingClientRect().height / line),
    tip: title.getAttribute('title'),
    pill_above: pill ? pill.getBoundingClientRect().bottom <= title.getBoundingClientRect().top + 1 : null,
  };
}"""


def _side(seeded: Seeded, target_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{target_id}")
        expect(page.locator("#linked-in .rel")).to_be_visible()
        expect(page.locator("#linked-out .rel")).to_be_visible()
        expect(page.locator("#mentioned .rel")).to_be_visible()
        for host in ("linked-in", "linked-out", "mentioned"):
            out[host] = page.evaluate(MEASURE, host)
        browser.close()
    return out


async def test_linked_and_mentioned_titles_are_clamped_with_the_pill_above(seeded: Seeded) -> None:
    target = await seeded.svc.add_item(title="Draft pricing page", is_task=False)
    source = await seeded.svc.add_item(title=LONG, is_task=False)
    other = await seeded.svc.add_item(title=LONG + " (out)", is_task=False)
    await seeded.svc.add_item(
        title=LONG + " (mention)", body="We read the draft pricing page.", is_task=False
    )
    await seeded.svc.link_items(
        from_item_id=str(source.id), to_item_id=str(target.id), link_type="references"
    )
    await seeded.svc.link_items(
        from_item_id=str(target.id), to_item_id=str(other.id), link_type="references"
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _side(seeded, str(target.id)))
    for host in ("linked-in", "linked-out", "mentioned"):
        assert out[host]["title_lines"] <= 2, host
        assert out[host]["tip"] and out[host]["tip"].startswith("PLA-1000"), host
    assert out["linked-in"]["pill_above"] is True
    assert out["linked-out"]["pill_above"] is True
