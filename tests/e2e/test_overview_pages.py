# ruff: noqa: E501, F811
"""Overview pages (Projects, Tags, Tree, Map) say what a row is in words a reader can act on."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security import api_keys as ak  # noqa: E402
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


def _small_shell_items(seeded: Seeded, project_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        narrow = browser.new_context(viewport={"width": 320, "height": 700}).new_page()
        narrow.goto(f"{seeded.base_url}/insights")
        button = narrow.locator("#range button", has_text="4 weeks")
        expect(button).to_be_visible()
        out["seg_button_h"] = button.evaluate("b => b.getBoundingClientRect().height")
        narrow.goto(f"{seeded.base_url}/map")
        narrow.wait_for_load_state("networkidle")
        out["phone_map_seg"] = narrow.locator(".seg[aria-label=View]").is_visible()
        narrow.close()

        touch = browser.new_context(
            viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True
        ).new_page()
        touch.goto(f"{seeded.base_url}/today")
        touch.get_by_role("button", name="Menu").click()
        expect(touch.locator("#side.open")).to_be_visible()
        out["menu_kbd"] = [k for k in touch.locator("#side kbd").all() if k.is_visible()]
        touch.close()

        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/{project_id}")
        expect(page.locator("#blocking-sec")).to_be_visible()
        out["block_gap"] = page.evaluate(
            "() => document.getElementById('blocking-sec').getBoundingClientRect().top"
            " - document.getElementById('sub-sec').getBoundingClientRect().bottom"
        )
        page.goto(f"{seeded.base_url}/projects?show=archived")
        expect(page.locator('[data-show="archived"]')).to_be_visible()
        page.wait_for_load_state("networkidle")
        out["archived_from_url"] = page.locator('[data-show="archived"]').get_attribute(
            "aria-selected"
        )
        page.locator('[data-show="active"]').click()
        expect(page.locator("#list tr", has_text="Old work")).to_have_count(0)
        out["active_url"] = page.url
        page.locator('[data-show="archived"]').click()
        expect(page.locator("#list tr", has_text="Old work")).to_be_visible()
        out["archived_url"] = page.url

        page.goto(f"{seeded.base_url}/activity")
        tab = page.locator("[data-act-tab=all]")
        expect(tab.locator(".count")).not_to_have_text("")
        out["activity_count"] = tab.locator(".count").inner_text()

        page.goto(f"{seeded.base_url}/search?q=Batch")
        expect(page.locator("[data-search-in=tasks] .count")).to_be_visible()
        out["search_tasks_count"] = page.locator("[data-search-in=tasks] .count").inner_text()

        page.goto(f"{seeded.base_url}/tags")
        page.locator("[data-tagconfirm=lonely]").first.click()
        out["tag_delete_class"] = page.locator("[data-tagdel=lonely]").first.get_attribute("class")

        page.goto(f"{seeded.base_url}/agents")
        tiles = page.locator(".tile-strip")
        # The page draws placeholder tiles first; wait for the filled tool set, not the label.
        expect(tiles).to_contain_text("All tools")
        out["agents_tiles"] = tiles.inner_text()
        browser.close()
    return out


async def test_the_small_shell_items(seeded: Seeded) -> None:
    svc = seeded.svc
    project = await svc.create_project("Launch")
    await svc.create_project("Docs", project.id)
    first = await svc.add_item(title="Pick a date", is_task=True, project_id=project.id)
    then = await svc.add_item(title="Send invites", is_task=True, project_id=project.id)
    await svc.add_dependency(first.id, then.id)
    old = await svc.create_project("Old work")
    await svc.archive_project(old.id)
    for n in range(55):
        await svc.add_item(title=f"Batch {n}", is_task=True)
    await svc.add_item(title="Tagged once", tags=["lonely"])
    await ak.mint(svc.cache, label="Claude laptop", scope="write", kind="agent")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _small_shell_items(seeded, project.id)
    )
    # SHELL-26: "4 weeks" broke onto two lines at 320 px.
    assert out["seg_button_h"] <= 30
    # SHELL-32: on a phone the Map offered a segmented control with only "List" in it.
    assert out["phone_map_seg"] is False
    # SHELL-30: the phone Menu sheet showed keyboard shortcut caps.
    assert out["menu_kbd"] == []
    # SHELL-27: "Blocking the most" sat against the last sub-project row.
    assert out["block_gap"] >= 24
    # SHELL-29: the Archived tab could not be linked to.
    assert out["archived_from_url"] == "true"
    assert out["active_url"].endswith("/projects") and out["archived_url"].endswith(
        "/projects?show=archived"
    )
    # SHELL-31: page sizes read as totals ("Everyone 50", "Tasks 41").
    assert out["activity_count"].endswith("+")
    assert out["search_tasks_count"].endswith("+")
    # SHELL-33: the destructive tag confirm was the accent "go" button; Agents showed an env var.
    assert "danger" in out["tag_delete_class"] and "primary" not in out["tag_delete_class"]
    assert "NOTESMCP_" not in out["agents_tiles"] and "All tools" in out["agents_tiles"]
