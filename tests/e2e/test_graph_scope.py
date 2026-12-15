# ruff: noqa: F811
"""C35: Tree and Map open for one project, and keep the project and view in the address."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _seed(seeded: Seeded) -> str:
    svc = seeded.svc
    billing = await svc.create_project("Billing")
    epic = await svc.add_item(title="Billing epic", is_task=True, project_id=billing.id)
    step = await svc.add_item(title="Invoice step", is_task=True, project_id=billing.id)
    await svc.set_parent(step.id, epic.id)
    blocker = await svc.add_item(title="Billing blocker", is_task=True, project_id=billing.id)
    await svc.add_dependency(blocker.id, step.id)
    other = await svc.add_item(title="Unrelated epic", is_task=True)
    kid = await svc.add_item(title="Unrelated step", is_task=True)
    await svc.set_parent(kid.id, other.id)
    return str(billing.id)


def _scoped(seeded: Seeded, project: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        out: dict[str, Any] = {}
        page.goto(f"{seeded.base_url}/projects/{project}")
        out["tree_href"] = page.get_by_role("link", name="Open tree").get_attribute("href")
        out["map_href"] = page.get_by_role("link", name="Open map").get_attribute("href")
        page.goto(f"{seeded.base_url}{out['tree_href']}")
        expect(page.locator("#view")).to_contain_text("Billing epic")
        expect(page.locator("#graph-project")).to_have_value(project)
        out["tree_has_other"] = "Unrelated" in page.locator("#view").inner_text()
        page.locator("[data-filter='attention']").click()
        expect(page).to_have_url(f"{seeded.base_url}/tree?project={project}&show=attention")
        page.reload()
        expect(page.locator("[data-filter='attention']")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#graph-project")).to_have_value(project)
        page.locator("#graph-project").select_option("")
        expect(page).to_have_url(f"{seeded.base_url}/tree?show=attention")
        page.goto(f"{seeded.base_url}{out['map_href']}")
        expect(page.locator("#view")).to_contain_text("Billing blocker")
        expect(page.locator("#graph-project")).to_have_value(project)
        page.locator("[data-view='list']").click()
        expect(page).to_have_url(f"{seeded.base_url}/map?project={project}&view=list")
        page.reload()
        expect(page.locator("[data-view='list']")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#graph-project")).to_have_value(project)
        browser.close()
    return out


async def test_tree_and_map_open_for_the_project_and_keep_it(seeded: Seeded) -> None:
    project = await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _scoped(seeded, project))
    assert out["tree_href"] == f"/tree?project={project}", out
    assert out["map_href"] == f"/map?project={project}", out
    assert out["tree_has_other"] is False, out


async def _two_projects(seeded: Seeded) -> tuple[str, str]:
    svc = seeded.svc
    ids = []
    for name in ("Alpha", "Beta"):
        project = await svc.create_project(name)
        epic = await svc.add_item(title=f"{name} epic", is_task=True, project_id=project.id)
        step = await svc.add_item(title=f"{name} step", is_task=True, project_id=project.id)
        await svc.set_parent(step.id, epic.id)
        await svc.add_item(title=f"{name} loose", is_task=True, project_id=project.id)
        ids.append(str(project.id))
    return ids[0], ids[1]


def _late_loose_answer(seeded: Seeded, alpha: str, beta: str) -> dict[str, Any]:
    held: dict[str, Any] = {}

    def handler(route: Any) -> None:
        url = route.request.url
        if "loose=true" in url and alpha in url and "route" not in held:
            held["route"], held["old"] = route, route.fetch()
        else:
            route.continue_()

    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route("**/api/ui/tree*", handler)
        page.goto(f"{seeded.base_url}/tree?project={alpha}")
        expect(page.locator("#view")).to_contain_text("Alpha epic")
        page.locator("#graph-project").select_option(beta)
        expect(page.locator("#view")).to_contain_text("Beta loose")
        out: dict[str, Any] = {"held": "route" in held}
        if "route" in held:
            held["route"].fulfill(response=held["old"])
        page.wait_for_timeout(800)
        view = page.locator("#view").inner_text()
        out["alpha_in_beta"] = "Alpha loose" in view
        out["beta_kept"] = "Beta loose" in view
        browser.close()
    return out


async def test_a_late_no_parent_answer_from_the_previous_project_is_dropped(
    seeded: Seeded,
) -> None:
    alpha, beta = await _two_projects(seeded)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _late_loose_answer(seeded, alpha, beta)
    )
    assert out["held"], out
    assert out["beta_kept"] and not out["alpha_in_beta"], out
