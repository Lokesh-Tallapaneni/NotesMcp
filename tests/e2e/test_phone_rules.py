"""Phone rules: no table header, header actions on one row, nothing empty drawn as a section."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_phone_layout import PHONE, VISIBLE_HEADERS  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Every visible button or link in the header's action area, by its top edge. The Tree's project
# picker has a line of its own on a phone ("All projects" never wraps); the rest share one row.
ACTION_TOPS = """() => [...document.querySelectorAll(
  '.page-head :is(.btn, .seg, select:not(#graph-project))')]
  .filter(e => e.getBoundingClientRect().height > 0)
  .map(e => Math.round(e.getBoundingClientRect().top))"""


def _tables(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
        for path, action in (("/archive", "Restore"), ("/tags", "Actions for")):
            page.goto(f"{seeded.base_url}{path}")
            row = page.locator("#main tbody tr").first
            expect(row).to_be_visible()
            button = row.get_by_role("button", name=action)
            box = button.bounding_box() if button.count() else None
            out[path] = {
                "headers": page.evaluate(VISIBLE_HEADERS),
                "action_on_screen": bool(box) and box["x"] + box["width"] <= PHONE["width"],
                "title_lines": round(row.locator("td").first.bounding_box()["height"] / 20),
            }
        browser.close()
    return out


async def test_archive_and_tags_on_a_phone_have_no_header_and_keep_their_actions(
    seeded: Seeded,  # noqa: F811
) -> None:
    gone = await seeded.svc.add_item(
        title="An archived item with a fairly long title", is_task=True
    )
    await seeded.svc.archive_item(gone.id)
    await seeded.svc.add_item(title="Tagged", is_task=True, tags=["errand"])
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tables(seeded))
    for path, got in out.items():
        assert got["headers"] == [] and got["action_on_screen"], (path, got)


def _header_rows(seeded: Seeded, paths: list[str]) -> dict[str, list[int]]:  # noqa: F811
    out: dict[str, list[int]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
        for path in paths:
            page.goto(f"{seeded.base_url}{path}")
            page.wait_for_load_state("networkidle")
            out[path] = sorted(set(page.evaluate(ACTION_TOPS)))
        browser.close()
    return out


async def test_a_phone_header_keeps_its_actions_on_one_row(seeded: Seeded) -> None:  # noqa: F811
    proj = await seeded.svc.create_project("Header project")
    await seeded.svc.add_item(title="Header task", is_task=True, project_id=proj.id)
    paths = [f"/projects/{proj.id}", "/tree", "/projects"]
    out = await asyncio.to_thread(_in_browser_thread, lambda: _header_rows(seeded, paths))
    wrapped = {path: tops for path, tops in out.items() if len(tops) > 1}
    assert not wrapped, str(wrapped)


def _empty(seeded: Seeded, project_id: str) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/{project_id}")
        expect(page.locator("#tasks .task, #tasks .row").first).to_be_visible()
        page.wait_for_load_state("networkidle")
        out["project updates"] = page.locator("#h-updates").is_visible()
        page.goto(f"{seeded.base_url}/agents")
        page.wait_for_load_state("networkidle")
        out["agents"] = page.locator("#main").inner_text()
        page.goto(f"{seeded.base_url}/review")
        expect(page.locator("#list .empty, .empty").first).to_be_visible()
        out["review legend"] = page.locator("#inbox-keys").is_visible()
        page.goto(f"{seeded.base_url}/archive")
        expect(page.locator(".empty").first).to_be_visible()
        out["archive controls"] = [
            sel for sel in ("#filter", "#empty-archive") if page.locator(sel).is_visible()
        ]
        browser.close()
    return out


async def test_nothing_empty_is_drawn_as_a_section(seeded: Seeded) -> None:  # noqa: F811
    proj = await seeded.svc.create_project("Quiet project")
    await seeded.svc.add_item(title="Quiet task", is_task=True, project_id=proj.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _empty(seeded, str(proj.id)))
    assert out["project updates"] is False
    assert "No keys yet" not in out["agents"] and "introduced itself" not in out["agents"]
    assert out["review legend"] is False
    assert out["archive controls"] == []
