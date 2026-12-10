# ruff: noqa: E501, F811
"""Overview pages (Projects, Tags, Tree, Map) say what a row is in words a reader can act on."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _due_in_days(seeded: Seeded, item_id: str, days: int) -> None:
    """Set a due date directly: the write path refuses a date in the past."""
    when = seeded.svc.local_day.now() + timedelta(days=days)
    await seeded.svc.cache._require_conn().execute(
        "UPDATE items SET due_at = ? WHERE id = ?", (when.isoformat(), item_id)
    )


def _next_due_cells(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        for name in ("Behind", "Ahead"):
            cell = page.locator("#list tr", has_text=name).locator("td").nth(6)
            expect(cell).to_contain_text(f"{name} task")
            out[name] = {
                "text": cell.inner_text(),
                "first": cell.locator("span").first.get_attribute("class"),
            }
        browser.close()
    return out


async def test_an_overdue_next_due_reads_as_overdue_first(seeded: Seeded) -> None:
    for name, days in (("Behind", -3), ("Ahead", 4)):
        project = await seeded.svc.create_project(name)
        task = await seeded.svc.add_item(title=f"{name} task", is_task=True, project_id=project.id)
        await _due_in_days(seeded, str(task.id), days)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _next_due_cells(seeded))
    # It showed "Fri 20 Nov" in grey after the title, like a date still to come.
    assert out["Behind"]["first"] == "due-over"
    assert out["Behind"]["text"].startswith("3 days overdue")
    assert out["Ahead"]["first"] == "meta nums"
    assert "overdue" not in out["Ahead"]["text"]


def _tags_table(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tags")
        row = page.locator("#list tr", has_text="#ops")
        expect(row).to_be_visible()
        out = {
            "heads": page.locator("#list th").all_inner_texts(),
            "chips": page.locator("#list .src-tag").all_inner_texts(),
            "cells": row.locator("td").count(),
        }
        browser.close()
    return out


async def test_tags_name_no_source_while_only_one_is_connected(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Rotate keys", is_task=True, tags=["ops"])
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tags_table(seeded))
    # Each row carried a bare short code chip that named nothing a reader knows.
    assert out["chips"] == []
    assert "Comes from" not in out["heads"]
    assert out["cells"] == len(out["heads"])


LONG = "Investigate flaky payment webhook retries on staging"

# Each card's title lines: their text, and how far the widest runs past the card's right edge.
MAP_CARD = """(title) => {
  const card = [...document.querySelectorAll('#map-panel svg a')].find((a) => (a.getAttribute('aria-label') || '').startsWith(title));
  if (!card) return null;
  const rect = card.querySelector('rect').getBBox();
  const lines = [...card.querySelectorAll('text.map-title tspan')];
  return {
    label: card.getAttribute('aria-label'),
    text: lines.map((t) => t.textContent).join(' '),
    overflow: Math.max(...lines.map((t) => { const b = t.getBBox(); return b.x + b.width - (rect.x + rect.width); })),
    below: Math.max(...[...card.querySelectorAll('text')].map((t) => { const b = t.getBBox(); return b.y + b.height - (rect.y + rect.height); })),
  };
}"""


def _map_card(seeded: Seeded) -> Any:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/map")
        page.wait_for_selector("#map-panel svg a")
        out = page.evaluate(MAP_CARD, LONG)
        browser.close()
    return out


async def test_map_cards_show_two_lines_of_title_inside_the_card(seeded: Seeded) -> None:
    first = await seeded.svc.add_item(title=LONG, is_task=True)
    then = await seeded.svc.add_item(title="Ship the fix", is_task=True)
    await seeded.svc.add_dependency(first.id, then.id)
    card = await asyncio.to_thread(_in_browser_thread, lambda: _map_card(seeded))
    # Titles were cut at 23 characters ("Investigate flaky paym…").
    assert card is not None, "the card is named by its full title"
    assert card["label"].startswith(LONG)
    assert card["text"].startswith("Investigate flaky payment webhook")
    assert card["overflow"] <= 0 and card["below"] <= 0


def _tree_icons(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tree")
        out: dict[str, Any] = {}
        for title in ("Release plan", "Cut the branch"):
            row = page.locator("table.tree-grid tr", has=page.locator("a.title", has_text=title))
            expect(row).to_be_visible()
            out[title] = row.locator("svg.st").first.get_attribute("aria-label")
        out["legend"] = page.locator(".s-96dce40").inner_text()
        browser.close()
    return out


async def test_the_tree_marks_a_note_as_a_note_not_an_open_task(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Release plan", body="Steps")
    task = await seeded.svc.add_item(title="Cut the branch", is_task=True)
    await seeded.svc.set_parent(task.id, note.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tree_icons(seeded))
    # The note carried the open-task ring, labelled "Open".
    assert out["Release plan"] == "Note"
    assert out["Cut the branch"] == "Open"
    assert "Note" in out["legend"]
