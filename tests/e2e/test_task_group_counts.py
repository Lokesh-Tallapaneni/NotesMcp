# ruff: noqa: F811
"""Tasks group headers count their whole group, not only the first rows on screen (B-B8)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _heads(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        view = page.request.get(f"{seeded.base_url}/api/ui/tasks/view?limit=2000", headers=HDR)
        out["no_project"] = sum(1 for t in view.json()["items"] if not t["project_name"])
        page.goto(f"{seeded.base_url}/tasks")
        head = page.locator(".group-head", has_text="No project")
        expect(head).to_be_visible()
        out["head"] = head.inner_text()
        out["rows_on_screen"] = page.locator(".task[data-id]").count()
        browser.close()
    return out


async def test_a_group_header_counts_every_task_in_the_group(seeded: Seeded) -> None:
    for n in range(105):
        await seeded.svc.add_item(title=f"Loose task {n}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _heads(seeded))
    # The page shows the first 100 rows; the header still names the whole group.
    assert out["rows_on_screen"] == 100
    assert out["head"].split("\n")[-1].strip() == f"{out['no_project']} open"
