# ruff: noqa: F811
"""Find in tree keeps each match with its parents and children; rows show the icon alone and
the key opens on demand."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tree")
        grid = page.locator("table.tree-grid")
        epic = grid.locator("tr", has=page.locator("a.title", has_text="Checkout epic"))
        expect(epic).to_be_visible()
        out["epic_row_text"] = epic.locator("td").first.inner_text()
        out["key_before"] = page.get_by_role("dialog", name="Key").count()
        out["footnote"] = page.get_by_text("Checklist tasks inside a story").count()

        page.get_by_role("searchbox", name="Find in tree").fill("login")
        expect(grid.locator("a.title", has_text="Payments story")).to_have_count(0)
        expect(grid.locator("a.title", has_text="Fix the login bug")).to_be_visible()
        expect(grid.locator("a.title", has_text="Login docs")).to_be_visible()
        out["shown"] = sorted(grid.locator("a.title").all_inner_texts())
        out["url"] = page.url

        page.get_by_role("searchbox", name="Find in tree").fill("zzz nothing")
        expect(page.get_by_text("Nothing in the tree matches “zzz nothing”.")).to_be_visible()
        out["search_all"] = page.get_by_role("link", name="Search everything").get_attribute("href")

        key = page.get_by_role("button", name="Key")
        key.click()
        out["key"] = page.get_by_role("dialog", name="Key").inner_text()
        out["key_expanded"] = key.get_attribute("aria-expanded")
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog", name="Key")).to_have_count(0)
        out["key_closed"] = key.get_attribute("aria-expanded")

        page.get_by_role("searchbox", name="Find in tree").fill("")
        expect(epic).to_be_visible()
        expect(page).to_have_url(f"{seeded.base_url}/tree")
        browser.close()
    return out


async def test_find_in_tree_keeps_matches_in_place_and_the_key_opens_on_demand(
    seeded: Seeded,
) -> None:
    svc = seeded.svc
    epic = await svc.add_item(title="Checkout epic", is_task=True)
    story = await svc.add_item(title="Sign-in story", is_task=True)
    await svc.set_parent(story.id, epic.id)
    bug = await svc.add_item(title="Fix the login bug", is_task=True)
    await svc.set_parent(bug.id, story.id)
    other = await svc.add_item(title="Payments story", is_task=True)
    await svc.set_parent(other.id, epic.id)
    await svc.add_item(title="Login docs", is_task=False)
    await svc.add_item(title="Groceries", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert "Task" not in out["epic_row_text"] and "Note" not in out["epic_row_text"]
    assert out["key_before"] == 0 and out["footnote"] == 0
    # The match with its parents, and the loose note under No parent; Payments and Groceries go.
    shown, parents = set(out["shown"]), {"Checkout epic", "Sign-in story"}
    assert parents | {"Fix the login bug", "Login docs"} <= shown
    assert not {"Payments story", "Groceries"} & shown
    assert all("login" in t.lower() or t in parents for t in shown)
    assert out["url"].endswith("/tree?q=login")
    # The tree matches titles only; a miss offers the search that also reads bodies.
    assert out["search_all"] == "/search?q=zzz%20nothing"
    assert "Overdue" in out["key"] and "Note" in out["key"] and "Progress counts" in out["key"]
    assert out["key_expanded"] == "true" and out["key_closed"] == "false"
