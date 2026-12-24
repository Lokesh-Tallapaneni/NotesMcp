# ruff: noqa: F811
"""An archived project claims no figures: its items are hidden, so all would read 0 (R4M-B3)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HIDDEN = "hidden until you restore it"


def _archived_views(seeded: Seeded, project_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        page.locator('[data-show="archived"]').click()
        row = page.locator("#list tr", has_text="Shelved")
        expect(row).to_be_visible()
        # Said once for the whole list, not on every row.
        expect(page.locator("#list")).to_contain_text(
            "Their tasks and notes are hidden until you restore them."
        )
        out["row"] = row.inner_text()
        out["bars"] = row.locator("[role=img]").count()
        page.goto(f"{seeded.base_url}/projects/{project_id}")
        notice = page.locator("#project-missing")
        expect(notice).to_contain_text(HIDDEN)
        out["tiles_hidden"] = page.locator("#sub").inner_text() == "Archived"
        out["body_hidden"] = page.locator("#project-body").is_hidden()
        notice.get_by_role("button", name="Restore").click()
        expect(page.locator(".toast", has_text="Restored: Shelved")).to_be_visible()
        # C27: the figures are one line under the title.
        expect(page.locator("#sub")).to_contain_text("done")
        out["tiles"] = page.locator("#sub").inner_text()
        browser.close()
    return out


async def test_an_archived_project_shows_no_figures_and_restores_from_its_page(
    seeded: Seeded,
) -> None:
    project = await seeded.svc.create_project("Shelved")
    for n in range(4):
        task = await seeded.svc.add_item(title=f"Shelved {n}", is_task=True, project_id=project.id)
        if n < 3:
            await seeded.svc.mark_done(task.id)
    await seeded.svc.archive_project(project.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archived_views(seeded, project.id))
    # It read "0 items", "On track" and a 0% bar although three of four tasks were done.
    assert "0 items" not in out["row"] and "On track" not in out["row"] and out["bars"] == 0
    assert out["tiles_hidden"] and out["body_hidden"]
    # Restored, its real figures come back.
    assert "3 of 4 done" in out["tiles"]
