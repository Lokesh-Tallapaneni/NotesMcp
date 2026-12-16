# ruff: noqa: F811
"""C39: a tag on the item page opens its tasks, and only its x removes it, with Undo."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _tags(page: Any, item_id: str) -> list[str]:
    return list(
        page.evaluate(
            "async (id) => (await (await fetch('/api/ui/items/' + id + '/view')).json()).tag_names",
            item_id,
        )
    )


def _flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        remove = page.get_by_role("button", name="Remove tag #urgent")
        expect(remove).to_be_visible()
        page.get_by_role("link", name="#urgent").click()
        page.wait_for_url("**/tasks?**")
        out["opened"] = page.url.split("/tasks", 1)[1]
        page.go_back()
        remove.click()
        toast = page.get_by_text("Untagged #urgent: Book flights")
        expect(toast).to_be_visible()
        expect(page.get_by_role("link", name="#urgent")).to_have_count(0)
        out["after_remove"] = _tags(page, item_id)
        page.get_by_role("button", name="Undo").click()
        expect(page.get_by_role("link", name="#urgent")).to_be_visible()
        out["after_undo"] = sorted(_tags(page, item_id))
        browser.close()
    return out


async def test_a_tag_opens_its_tasks_and_its_x_removes_it_with_undo(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Book flights", is_task=True, tags=["travel", "urgent"])
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded, str(item.id)))
    assert out["opened"] == "?tag=urgent&label=%23urgent"
    assert out["after_remove"] == ["travel"]
    assert out["after_undo"] == ["travel", "urgent"]
