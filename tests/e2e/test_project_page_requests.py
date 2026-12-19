# ruff: noqa: F811
"""A project's page reads only its own view, and draws a long task list a hundred at a time."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded, pid: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        lists: list[str] = []

        def note(request: Any) -> None:
            if request.url.split("?")[0].endswith("/api/v1/projects"):
                lists.append(request.url)

        page.on("request", note)
        page.goto(f"{seeded.base_url}/projects/{pid}")
        rows = page.locator("#tasks .row")
        expect(rows).to_have_count(100)
        out: dict[str, Any] = {"crumbs": page.locator("#crumbs").inner_text()}
        out["subs"] = page.locator("#subprojects .row").all_inner_texts()
        page.get_by_role("button", name="Show more").click()
        expect(rows).to_have_count(150)
        out["more_left"] = page.get_by_role("button", name="Show more").count()
        out["focus"] = page.evaluate("() => document.activeElement.textContent")
        out["lists"] = len(lists)
        browser.close()
        return out


async def test_a_project_page_reads_one_view_and_pages_its_tasks(seeded: Seeded) -> None:
    svc = seeded.svc
    top = await svc.create_project("Data")
    api = await svc.create_project("API", parent_id=top.id)
    await svc.create_project("Auth", parent_id=api.id)
    for n in range(150):
        await svc.add_item(title=f"Task {n:03}", is_task=True, project_id=api.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded, str(api.id)))
    assert out["lists"] == 0, out
    assert out["crumbs"] == "Projects \u203a Data" and out["subs"] == ["Auth"], out
    assert out["more_left"] == 0 and out["focus"].startswith("Task"), out
