# ruff: noqa: F811
"""The palette previews items and notes only; a project entry asks for no item preview (B-B15)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _palette(seeded: Seeded, project_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {"views": []}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.on("request", lambda r: "/view" in r.url and out["views"].append(r.url))
        page.goto(f"{seeded.base_url}/today")
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("project:previewless")
        # The project row comes first, ahead of See all results, so it is the selected one.
        row = page.locator("#palette-list .pal-row").first
        expect(row).to_have_attribute("aria-selected", "true")
        expect(row).to_contain_text("Previewless")
        out["rows"] = page.eval_on_selector_all(
            "#palette-list .pal-row",
            "rs => rs.map(r => [r.textContent, r.getAttribute('aria-selected')])",
        )
        page.wait_for_timeout(300)
        out["preview_hidden"] = page.locator("#palette-preview").is_hidden()
        page.locator("#palette-input").fill("Previewed note")
        expect(page.locator("#palette-preview", has_text="Previewed note")).to_be_visible()
        browser.close()
    out["project_views"] = [u for u in out["views"] if project_id in u]
    return out


async def test_a_project_entry_shows_no_item_preview(seeded: Seeded) -> None:
    project = await seeded.svc.create_project("Previewless")
    await seeded.svc.add_item(title="Previewed note", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _palette(seeded, str(project.id)))
    selected = [text for text, sel in out["rows"] if sel == "true"]
    assert selected and selected[0].startswith("Previewless"), out
    assert out["project_views"] == [] and out["preview_hidden"], out


def _item_row_text(seeded: Seeded) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("Source chip probe")
        row = page.locator("#palette-list .pal-row", has_text="Source chip probe").first
        expect(row).to_be_visible()
        text = row.inner_text()
        browser.close()
    return text


async def test_with_one_source_a_palette_row_names_no_source(seeded: Seeded) -> None:
    """E-B17: rows show only what differs from the default; one source is the default."""
    await seeded.svc.add_item(title="Source chip probe", is_task=True)
    text = await asyncio.to_thread(_in_browser_thread, lambda: _item_row_text(seeded))
    assert "Local" not in text and "local" not in text, text
