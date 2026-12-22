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
  const kind = row.querySelector('.rel-body > .meta');
  const line = parseFloat(getComputedStyle(title).lineHeight) || 20;
  return {
    title_lines: Math.round(title.getBoundingClientRect().height / line),
    tip: title.getAttribute('title'),
    boxed: row.querySelector('.pill') !== null,
    kind: kind ? kind.textContent : null,
    kind_below: kind ? kind.getBoundingClientRect().top >= title.getBoundingClientRect().bottom - 1 : null,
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


async def test_linked_and_mentioned_titles_are_clamped_and_only_an_unusual_link_kind_is_named(
    seeded: Seeded,
) -> None:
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
        from_item_id=str(target.id), to_item_id=str(other.id), link_type="duplicates"
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _side(seeded, str(target.id)))
    for host in ("linked-in", "linked-out", "mentioned"):
        assert out[host]["title_lines"] <= 2, host
        assert out[host]["tip"] and out[host]["tip"].startswith("PLA-1000"), host
        # The kind is never a bordered box that reads as a button.
        assert out[host]["boxed"] is False, host
    # Most links are references, so that kind is not named; another kind is quiet text under the title.
    assert out["linked-in"]["kind"] is None
    assert out["linked-out"]["kind"] == "duplicates" and out["linked-out"]["kind_below"] is True


def _marks(seeded: Seeded, item_id: str) -> list[str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#linked-out .rel")).to_have_count(3)
        marks: list[str] = page.eval_on_selector_all(
            "#linked-out .rel",
            "rows => rows.map(r => { const s = r.querySelector('svg.st');"
            " return r.querySelector('.rel-title').textContent + ':' + (s ? s.getAttribute('aria-label') : '-'); })",
        )
        browser.close()
    return sorted(marks)


async def test_a_link_row_shows_whether_it_is_a_task_or_a_note(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Launch notes", is_task=False)
    call = await seeded.svc.add_item(title="Call the printer", is_task=True)
    paid = await seeded.svc.add_item(title="Pay the venue", is_task=True)
    await seeded.svc.mark_done(paid.id)
    brief = await seeded.svc.add_item(title="Press brief", is_task=False)
    for target in (call, paid, brief):
        await seeded.svc.link_items(from_item_id=str(note.id), to_item_id=str(target.id))
    marks = await asyncio.to_thread(_in_browser_thread, lambda: _marks(seeded, str(note.id)))
    assert marks == ["Call the printer:Open", "Pay the venue:Done", "Press brief:Note"]
