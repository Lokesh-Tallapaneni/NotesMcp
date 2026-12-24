# ruff: noqa: F811
"""Map views: a phone always has List; a view picked while a project loads waits for it."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._waits import wait_for_held  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _chain(seeded: Seeded) -> str:
    project = await seeded.svc.create_project("Launch")
    first = await seeded.svc.add_item(title="Draft plan", is_task=True, project_id=project.id)
    then = await seeded.svc.add_item(title="Ship plan", is_task=True, project_id=project.id)
    await seeded.svc.add_dependency(first.id, then.id)
    return str(project.id)


def _phone_link(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/map?view=graph")
        expect(page.locator(".stack-grid")).to_be_visible()
        out = {"url": page.url}
        browser.close()
    return out


async def test_a_shared_graph_link_opens_as_a_list_on_a_phone(seeded: Seeded) -> None:
    await _chain(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _phone_link(seeded))
    # The link keeps its choice for a wider screen.
    assert "view=graph" in out["url"]


def _switch_while_loading(seeded: Seeded, project_id: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{seeded.base_url}/map")
        expect(page.locator("#graph-project option", has_text="Launch")).to_have_count(1)
        held: list[Any] = []
        page.route("**/api/ui/map?**", lambda route: held.append(route))
        page.locator("#graph-project").select_option(project_id)
        page.locator("[data-view='list']").click()
        wait_for_held(page, held)
        held[0].continue_()
        expect(page.locator(".stack-grid")).to_be_visible()
        out = {"errors": errors, "rows": page.locator(".stack-grid tbody tr").count()}
        browser.close()
    return out


async def test_picking_a_view_while_a_project_loads_draws_it_when_it_arrives(
    seeded: Seeded,
) -> None:
    project_id = await _chain(seeded)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _switch_while_loading(seeded, project_id)
    )
    assert out["errors"] == [] and out["rows"] == 1
