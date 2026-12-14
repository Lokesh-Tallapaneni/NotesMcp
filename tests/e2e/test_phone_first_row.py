"""On a phone the first list row starts in the top third of the screen, on every list page."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from notesmcp.security import api_keys as ak  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

FIRST_TOP = """(sel) => {
  const el = [...document.querySelectorAll(sel)].find((e) => e.getClientRects().length);
  return el ? [Math.round(el.getBoundingClientRect().top), el.className || el.tagName] : null;
}"""

# The first content row of each page, wherever the page draws it.
ROW = (
    "#main .task[data-id], #main .row, #main tbody tr:not(.group-row), #main .cal-row,"
    " #main .tree-row, #main .agent-card, #main .ac-row, #main .note-title, #main h1.note-h"
)


def _tops(seeded: Seeded, paths: list[str]) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        for path in paths:
            page.goto(f"{seeded.base_url}{path}")
            page.wait_for_load_state("networkidle")
            out[path] = page.evaluate(FIRST_TOP, ROW)
        browser.close()
    return out


PATHS = ["/tasks", "/upcoming", "/projects", "{project}", "/agents", "/activity", "/tree", "/tags"]


async def test_the_first_row_starts_in_the_top_third_on_a_phone(seeded: Seeded) -> None:  # noqa: F811
    proj = await seeded.svc.create_project("Phone project")
    for index in range(6):
        await seeded.svc.add_item(
            title=f"Phone task {index}",
            is_task=True,
            project_id=proj.id,
            due_at=datetime.now(UTC) + timedelta(days=index - 2),
            tags=["phone"],
        )
    await ak.mint(seeded.svc.cache, label="Claude laptop", scope="write", kind="agent")
    paths = [p.format(project=f"/projects/{proj.id}") for p in PATHS]
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tops(seeded, paths))
    late = {path: top for path, top in out.items() if top is None or top[0] > 844 / 3}
    assert late == {}, out


def _reader(seeded: Seeded, note_id: str) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={note_id}")
        title = page.locator("#note-pane .note-title")
        title.wait_for()
        tops = page.evaluate(
            """() => ['[data-note-back]', '[data-note-pin]', '[data-note-edit]'].map(
                 (s) => Math.round(document.querySelector(s).getBoundingClientRect().top))"""
        )
        out = {
            "title_top": title.bounding_box()["y"],
            "head_shown": page.locator(".page-head").is_visible(),
            "bar_tops": tops,
            "tags": page.locator(".note-bar .tag").all_inner_texts(),
        }
        browser.close()
        return out


async def test_the_note_reader_on_a_phone_starts_with_the_note(seeded: Seeded) -> None:  # noqa: F811
    note = await seeded.svc.add_item(
        title="Trip plan", body="Pack light.", is_task=False, tags=["a1", "b2", "c3", "d4"]
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _reader(seeded, str(note.id)))
    assert out["title_top"] < 844 / 4, out
    assert out["head_shown"] is False, out
    assert len(set(out["bar_tops"])) == 1, out
    assert out["tags"] == ["#a1", "#b2", "+2"], out
