# ruff: noqa: F811
"""The item page steps through the list it came from, and draws nothing when opened directly."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _step_through_tasks(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        ids = page.eval_on_selector_all(".task[data-id]", "(rows) => rows.map((r) => r.dataset.id)")
        out["rows"] = len(ids)
        page.locator("body").press("j")
        page.locator("body").press("j")
        page.locator("body").press("Enter")
        page.wait_for_url(f"**/item/{ids[1]}")
        pager = page.locator("#list-pager")
        expect(pager).to_be_visible()
        out["second"] = pager.locator(".meta").inner_text()
        out["prev_on"] = pager.get_by_role("button", name="Previous").is_enabled()
        page.locator("body").press("]")
        page.wait_for_url(f"**/item/{ids[2]}")
        out["third"] = page.locator("#list-pager .meta").inner_text()
        page.locator("body").press("k")
        page.wait_for_url(f"**/item/{ids[1]}")
        # A key typed into the title is the title's, not a step.
        page.locator("#title").click()
        page.keyboard.press("]")
        page.wait_for_timeout(300)
        out["typing_stayed"] = page.url.endswith(f"/item/{ids[1]}")
        page.locator("#list-pager").get_by_role("link", name="Back to list").click()
        page.wait_for_url("**/tasks")
        page.wait_for_selector(".task[data-id]")
        last = ids[-1]
        page.goto(f"{seeded.base_url}/item/{last}")
        page.wait_for_selector("#page:not([hidden])")
        out["direct_hidden"] = page.locator("#list-pager").is_hidden()
        browser.close()
        out["errors"] = errors
    return out


async def test_an_item_opened_from_tasks_steps_to_its_neighbours_and_back_to_the_list(
    seeded: Seeded,
) -> None:
    for n in range(4):
        await seeded.svc.add_item(title=f"step {n}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _step_through_tasks(seeded))
    total = out["rows"]
    assert total >= 5, out
    assert out["second"] == f"2 of {total}"
    assert out["prev_on"] is True
    assert out["third"] == f"3 of {total}"
    assert out["typing_stayed"] is True
    assert out["direct_hidden"] is True
    assert out["errors"] == []
