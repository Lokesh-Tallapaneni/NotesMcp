# ruff: noqa: F811
"""A local project's page keeps its People list: add, remove with Undo, toasts name the person."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _add_and_remove(seeded: Seeded, pid: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/{pid}")
        section = page.locator("#people-sec")
        expect(section).to_be_visible()
        out["empty_rows"] = page.locator("#people .row").count()
        page.fill("#add-person-input", "Mira K")
        # Its button has its own name: the project's task form beside it is "Add".
        page.get_by_role("button", name="Add person", exact=True).click()
        expect(page.locator("#people .row")).to_have_count(1)
        out["added_toast"] = page.locator(".toast").last.inner_text()
        page.fill("#add-person-input", "mira k")
        page.press("#add-person-input", "Enter")
        expect(page.locator("#add-person-err")).not_to_be_empty()
        out["duplicate"] = page.locator("#add-person-err").inner_text()
        page.click('[aria-label="Remove Mira K"]')
        expect(page.locator("#people .row")).to_have_count(0)
        out["removed_toast"] = page.locator(".toast").last.inner_text()
        page.locator(".toast").last.get_by_role("button", name="Undo").click()
        expect(page.locator("#people .row")).to_have_count(1)
        browser.close()
    return out


def _synced_hidden(seeded: Seeded, pid: str) -> bool:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/{pid}")
        expect(page.locator("#tiles")).not_to_be_empty()
        page.wait_for_load_state("networkidle")
        hidden = page.locator("#people-sec").is_hidden()
        browser.close()
    return hidden


async def test_local_project_people_add_and_remove(seeded: Seeded) -> None:
    project = await seeded.svc.create_project("Household")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _add_and_remove(seeded, str(project.id))
    )
    assert out["empty_rows"] == 0
    assert "Added to People: Mira K" in out["added_toast"]
    assert out["duplicate"]
    assert "Removed from People: Mira K" in out["removed_toast"]


async def test_synced_project_has_no_people_editor(seeded: Seeded) -> None:
    await seeded.svc.cache.upsert_project(
        id="gh-proj", source="github", external_id="o/r", name="o/r"
    )
    hidden = await asyncio.to_thread(_in_browser_thread, lambda: _synced_hidden(seeded, "gh-proj"))
    assert hidden
