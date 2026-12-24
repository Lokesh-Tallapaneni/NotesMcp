# ruff: noqa: F811
"""The item page ignores the old project's people once the task has moved to another project."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._waits import wait_for_held  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
REFUSED = {"items": [], "can_assign": False, "can_add": False, "note": "Old project"}


def _move_while_people_load(seeded: Seeded, item_id: str, old: str, new: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        held: list[Any] = []
        page.route(f"**/projects/{old}/people", lambda route: held.append(route))
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#assignee-btn")).to_have_text("Asha")
        wait_for_held(page, held)
        with page.expect_request(f"**/projects/{new}/people"):
            page.evaluate(
                "([id, to]) => NM.itemActions.bulk({ action: 'move', project_id: to }, [id])"
                " .then(() => document.dispatchEvent(new CustomEvent('nm:changed')))",
                [item_id, new],
            )
        held[0].fulfill(status=200, content_type="application/json", body=json.dumps(REFUSED))
        page.wait_for_timeout(300)
        out = {
            "button": page.locator("#assignee-btn").count(),
            "text": page.locator("#assignee-dd").inner_text(),
        }
        browser.close()
    return out


async def test_an_old_projects_people_do_not_replace_the_picker(seeded: Seeded) -> None:
    old = await seeded.svc.create_project("Old")
    new = await seeded.svc.create_project("New")
    item = await seeded.svc.add_item(title="Moving task", is_task=True, project_id=old.id)
    await seeded.svc.cache.set_assignee(str(item.id), "Asha")
    out = await asyncio.to_thread(
        _in_browser_thread,
        lambda: _move_while_people_load(seeded, str(item.id), str(old.id), str(new.id)),
    )
    assert out["button"] == 1 and "Old project" not in out["text"], out
