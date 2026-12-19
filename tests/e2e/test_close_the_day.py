# ruff: noqa: E501, F811
"""E4 in a browser: Today is lighter and 'Close the day' shows what the day came to (design E04)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _flow(seeded: Seeded, planned_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector("#capture-input")
        page.wait_for_timeout(600)
        page.get_by_role("button", name="Close the day").click()
        expect(page.locator("#close-body h3").first).to_be_visible()
        out["sections"] = [
            h.inner_text().split("\n")[0] for h in page.locator("#close-body h3").all()
        ]
        out["body"] = page.locator("#close-body").inner_text()
        page.get_by_role("button", name="Move planned tasks to tomorrow").click()
        expect(page.locator(".toast.show", has_text="for tomorrow")).to_be_visible()
        out["planned_gone"] = page.evaluate(
            f"fetch('/api/ui/items/{planned_id}/view').then(r => r.json()).then(j => JSON.stringify(j.plan))"
        )
        browser.close()
    return out


async def test_s01_close_the_day(seeded: Seeded) -> None:
    from notesmcp.services import plans

    planned = await seeded.svc.add_item(title="Plan only", is_task=True)
    await plans.set_plan(seeded.svc, str(planned.id), "today")
    done = await seeded.svc.add_item(title="Finished it", is_task=True)
    await seeded.svc.mark_done(done.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded, str(planned.id)))
    assert [h.split(" ")[0] for h in out["sections"]] == ["Done", "Still", "Set"]
    assert "Finished it" in out["body"] and "Plan only" in out["body"]
    tomorrow = (seeded.svc.local_day.today() + timedelta(days=1)).isoformat()
    assert tomorrow in out["planned_gone"]


def _undo(seeded: Seeded, planned_id: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector("#capture-input")
        page.get_by_role("button", name="Close the day").click()
        expect(page.locator("#close-body h3").first).to_be_visible()
        page.get_by_role("button", name="Move planned tasks to tomorrow").click()
        toast = page.locator(".toast.show", has_text="for tomorrow")
        toast.get_by_role("button", name="Undo").click()
        page.wait_for_timeout(800)
        plan = page.evaluate(
            f"fetch('/api/ui/items/{planned_id}/view').then(r => r.json()).then(j => j.plan)"
        )
        browser.close()
    return {"plan": plan}


async def test_undo_of_move_to_tomorrow_puts_the_evening_plan_back(seeded: Seeded) -> None:
    from notesmcp.services import plans

    planned = await seeded.svc.add_item(title="Call after dinner", is_task=True)
    await plans.set_plan(seeded.svc, str(planned.id), "today", evening=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _undo(seeded, str(planned.id)))
    # Undo used to clear the plan, so the task left Today altogether.
    today = seeded.svc.local_day.today().isoformat()
    assert out["plan"] is not None and out["plan"]["day"] == today, out
    assert out["plan"]["evening"] is True, out
