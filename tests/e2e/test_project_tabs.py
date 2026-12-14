# ruff: noqa: F811
"""C3: a project opens on its tasks with Add task first; its figures sit under Overview."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _visit(seeded: Seeded, pid: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects/{pid}")
        expect(page.locator("#tasks .row").first).to_be_visible()
        out["primary"] = page.locator("#project-actions .btn.primary").inner_text().strip()
        out["tabs"] = page.locator("#project-tabs [role=tab]").all_inner_texts()
        out["tiles_hidden"] = page.locator("#tiles").is_hidden()
        out["burn_hidden"] = page.locator("#burn").is_hidden()
        page.locator("#project-actions .btn.primary").click()
        out["focused"] = page.evaluate("document.activeElement && document.activeElement.id")
        page.get_by_role("tab", name="Overview").click()
        expect(page.locator("#tiles")).to_be_visible()
        out["tasks_hidden"] = page.locator("#tasks").is_hidden()
        out["post_update"] = page.locator("#post-update").is_visible()
        out["burn_width"] = page.evaluate(
            "Math.round(document.querySelector('#burn svg').getBoundingClientRect().width)"
        )
        out["burn_viewbox"] = page.evaluate(
            "document.querySelector('#burn svg').viewBox.baseVal.width"
        )
        out["hash"] = page.evaluate("location.hash")
        page.reload()
        expect(page.locator("#tiles")).to_be_visible()
        out["after_reload"] = page.get_by_role("tab", name="Overview").get_attribute(
            "aria-selected"
        )
        browser.close()
    return out


async def test_a_project_opens_on_its_tasks_and_keeps_its_figures_under_overview(
    seeded: Seeded,
) -> None:
    project = await seeded.svc.create_project("Launch")
    await seeded.svc.add_item(title="Write the brief", is_task=True, project_id=project.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _visit(seeded, str(project.id)))
    assert out["primary"] == "Add task"
    assert out["tabs"] == ["Tasks", "Overview"]
    assert out["tiles_hidden"] and out["burn_hidden"]
    assert out["focused"] == "add-task-input"
    assert out["tasks_hidden"] and out["post_update"]
    # Drawn at the width it is shown at, not the 600 px probe used while the tab was hidden.
    assert abs(out["burn_width"] - out["burn_viewbox"]) <= 2
    assert out["hash"] == "#overview" and out["after_reload"] == "true"
