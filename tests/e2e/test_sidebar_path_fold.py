# ruff: noqa: F811
"""A starred project's path too long for the sidebar folds its middle, keeping its own name."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
SEP = " \u203a "


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        page.get_by_role("button", name="Star Milestone 9").click()
        # The sidebar lists every project; the deepest one is the one whose path must fold.
        link = page.locator("#side-projects a").filter(has_text="Milestone 9")
        expect(link).to_have_count(1)
        out["shown"] = link.locator(".side-label").inner_text()
        out["title"] = link.get_attribute("title")
        browser.close()
    return out


async def test_a_long_project_path_folds_its_middle_in_the_sidebar(seeded: Seeded) -> None:
    root = await seeded.svc.create_project("Platform")
    team = await seeded.svc.create_project("Platform Authentication Services", root.id)
    plan = await seeded.svc.create_project("Authentication reliability roadmap Q4", team.id)
    await seeded.svc.create_project("Milestone 9", plan.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    # It was cut at the end, losing the name that tells sibling milestones apart.
    assert out["shown"].startswith("Platform" + SEP + "\u2026" + SEP), out
    assert out["shown"].endswith("Milestone 9"), out
    whole = [root.name, team.name, plan.name, "Milestone 9"]
    assert out["title"] == SEP.join(whole)
