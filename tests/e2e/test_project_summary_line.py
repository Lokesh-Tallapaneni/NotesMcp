# ruff: noqa: F811
"""C27: a project opens on its tasks at tablet width, its figures in one summary line, no tiles."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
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
        page = browser.new_context(viewport={"width": 1024, "height": 768}).new_page()
        page.goto(f"{seeded.base_url}/projects/{pid}")
        first = page.locator("#tasks .row").first
        expect(first).to_be_visible()
        out["summary"] = page.locator("#sub").inner_text()
        out["first_row_top"] = (first.bounding_box() or {"y": 9999})["y"]
        out["next_due"] = page.locator("#next-sec").count()
        page.get_by_role("tab", name="Overview").click()
        expect(page.locator("#burn svg")).to_be_visible()
        out["tiles"] = page.locator("#tiles").count()
        out["overview_text"] = page.locator("#project-overview").inner_text()
        browser.close()
    return out


async def test_the_figures_are_one_line_and_the_tasks_come_first(seeded: Seeded) -> None:
    svc = seeded.svc
    project = await svc.create_project("Launch")
    late = datetime.now(UTC) - timedelta(days=2)
    await svc.add_item(title="Write the brief", is_task=True, project_id=project.id, due_at=late)
    await svc.add_item(title="Book the room", is_task=True, project_id=project.id)
    done = await svc.add_item(title="Pick a date", is_task=True, project_id=project.id)
    await svc.mark_done(done.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _visit(seeded, str(project.id)))
    assert out["summary"] == "1 of 3 done · 1 overdue", out
    assert out["first_row_top"] < 768 / 2, out
    assert out["next_due"] == 0
    assert out["tiles"] == 0
    assert "Days to target" not in out["overview_text"] and "Open" not in out["overview_text"]
