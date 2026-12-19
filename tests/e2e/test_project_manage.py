# ruff: noqa: F811
"""A project is renamed, moved and archived from its own page, as from the Projects list."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _menu(page: Any, action: str) -> None:
    page.get_by_role("button", name="Project actions").click()
    page.get_by_role("menuitem", name=action).click()


def _manage(seeded: Seeded, pid: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/{pid}")
        expect(page.locator("#title")).to_contain_text("Launch")
        dialog = page.locator("#manage-dialog")

        _menu(page, "Rename…")
        dialog.get_by_label("Name").fill("Launch v2")
        dialog.get_by_role("button", name="Save").click()
        expect(page.locator(".toast.show", has_text="Renamed to Launch v2")).to_be_visible()
        expect(page.locator("#title")).to_contain_text("Launch v2")

        _menu(page, "Move…")
        dialog.get_by_label("Into").select_option(label="Programs")
        dialog.get_by_role("button", name="Move").click()
        expect(page.locator(".toast.show", has_text="Moved into Programs")).to_be_visible()
        expect(page.locator("#crumbs")).to_contain_text("Programs")

        _menu(page, "Archive…")
        out["question"] = page.locator("#pm-h").inner_text()
        out["danger"] = dialog.locator("#pm-go.danger").count()
        dialog.get_by_role("button", name="Archive").click()
        toast = page.locator(".toast.show", has_text="Archived: Launch v2")
        expect(toast).to_be_visible()
        expect(page.locator("#restore-project")).to_be_visible()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#restore-project")).to_be_hidden()
        out["restored"] = page.locator("#project-actions").is_visible()
        browser.close()
    return out


async def test_rename_move_and_archive_from_the_project_page(seeded: Seeded) -> None:
    parent = await seeded.svc.create_project("Programs")
    project = await seeded.svc.create_project("Launch")
    await seeded.svc.add_item(title="Draft plan", is_task=True, project_id=project.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _manage(seeded, str(project.id)))
    assert out == {
        "question": "Archive Launch v2 with 1 open task?",
        "danger": 1,
        "restored": True,
    }
    assert parent.id
